#!/usr/bin/env python3
#
# Sets up an AWS account to run CMA sessions on a real AgentCore Runtime with an AgentCore
# Gateway, then runs one turn that needs both and prints what happened. `--region` picks
# us-east-1, us-east-2, or us-west-2 (the default).
#
#   python3 -I cma-env.py --profile my-account            # setup, then smoke
#   python3 -I cma-env.py --profile my-account setup      # only the resources
#   python3 -I cma-env.py --profile my-account smoke      # only the turn
#   python3 -I cma-env.py --profile my-account --dry-run  # reads, and prints the deploys
#
# `setup` deploys two CloudFormation stacks in the account the profile names, and is safe to run
# again:
#
#   1. cma-env-gateway, from gateway.yaml: an AgentCore Gateway (IAM auth) with one Lambda
#      target whose one tool, `add`, adds two integers.
#   2. cma-env, from cma-account.yaml, the template from the account setup instructions, with
#      Bedrock's service principal and the gateway. It holds the session role
#      ClaudeManagedAgentsSessionRole, the runtime role
#      CmaToolRunnerRuntimeRole, the ECR repository cma-tool-runner, and the AgentCore Runtime
#      cma_tool_runner on platform V2, which restores each container from a snapshot instead
#      of booting it.
#
# Between its two deploys of cma-env, it builds the tool runner image from
# bin/cma-tool-runner-linux-arm64 and image/ (needs docker with buildx) and pushes it to
# the stack's repository. The tag is a hash of those files and of the current digest of
# public.ecr.aws/amazonlinux/amazonlinux:2023, whose CA bundle the image copies, so an image
# already pushed for them is not rebuilt, and a new Amazon Linux 2023 release is. `--rebuild`
# builds anyway, `--image URI` uses yours instead, and `--skip-image` keeps the stack's current
# one. `--s3-mounts` builds the image that can mount a
# session's S3 folders, from image/Dockerfile.s3-mounts, with Mountpoint for Amazon S3 and
# libfuse2 that image/stage-mountpoint.py downloads and checks against pinned SHA-256s. It needs
# a tool runner build that takes `--tool-user`.
#
# `smoke` signs as the profile, against the region's Bedrock endpoint:
#
#   6. an agent with the toolset and the gateway (reused across runs while its config holds),
#   7. a session on the runtime, with the session role,
#   8. a turn asking for `bash` and then `add`, and
#   9. every event of the turn, then a verdict, and the container's log if the turn failed.
#
# Each run's session is deleted afterwards, which stops its container. `--keep-session` keeps it.
#
# `self-hosted` runs a turn on a tool runner on this machine instead of AgentCore, and needs only
# the session role from `setup`:
#
#   python3 -I cma-env.py --profile my-account self-hosted
#
#  10. an agent with the toolset and no gateway, and a session on the project's self-hosted id,
#  11. the tool runner build in bin/ for this machine (or the binary `--runner` names), started
#      in its self-hosted mode with the activation from the session's attachment route on
#      stdin, listening on nothing and signing as the profile, which then connects out to CMA,
#  12. a check that it connected, and
#  13. a turn asking for `bash`, its events, and a verdict that the command ran on this host.
#
# The calls are made with the AWS CLI v2 and curl 7.75 or newer (for --aws-sigv4), so nothing needs
# installing beyond those, Python 3.9 or newer, and docker. The profile needs permission to
# deploy CloudFormation stacks with named IAM roles, and must be for an IAM role, because the API
# refuses IAM users. Every action but `setup` checks that first.

import argparse
import hashlib
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMAGE = HERE / "image"
# AgentCore runs Linux ARM64 containers only, so the image always uses this build.
IMAGE_BINARY = HERE / "bin" / "cma-tool-runner-linux-arm64"
IMAGE_FILES = {
    "Dockerfile": IMAGE / "Dockerfile",
    "LICENSE": HERE / "LICENSE",
    "NOTICE": HERE / "NOTICE",
    "THIRD-PARTY-NOTICES": HERE / "THIRD-PARTY-NOTICES",
    "cma-tool-runner": IMAGE_BINARY,
}
# The image that can mount a session's S3 folders (--s3-mounts): this Dockerfile in place of
# image/Dockerfile, and mountpoint/, which this script writes into the build context.
S3_DOCKERFILE = IMAGE / "Dockerfile.s3-mounts"
# The image the Dockerfiles copy the CA bundle from. Its digest is part of the image's tag, so a
# new Amazon Linux 2023 release rebuilds the image.
CA_SOURCE_IMAGE = "public.ecr.aws/amazonlinux/amazonlinux:2023"
STAGE_MOUNTPOINT = IMAGE / "stage-mountpoint.py"
# What the S3 image's entrypoint passes. A tool runner build from before it refuses the argument
# and does not start.
TOOL_USER_FLAG = b"--tool-user="
# The template from the account setup instructions.
ACCOUNT_TEMPLATE = HERE / "cma-account.yaml"
GATEWAY_TEMPLATE = HERE / "gateway.yaml"
ACCOUNT_STACK = "cma-env"
GATEWAY_STACK = "cma-env-gateway"
REGIONS = ("us-east-1", "us-east-2", "us-west-2")
DEFAULT_REGION = "us-west-2"
SERVICE_PRINCIPAL = "bedrock.amazonaws.com"

SESSION_ROLE = "ClaudeManagedAgentsSessionRole"
RUNTIME_ROLE = "CmaToolRunnerRuntimeRole"
ECR_REPO = "cma-tool-runner"
RUNTIME_NAME = "cma_tool_runner"
MODEL = "us.anthropic.claude-sonnet-5-5"
MCP_SERVER = "tools"
ANTHROPIC_HEADERS = {
    "anthropic-version": "2023-06-01",
    "anthropic-beta": "managed-agents-2026-04-01",
}

TURN = (
    "Do these two steps in order, each with a tool. "
    "1. Run `uname -a && whoami && pwd` with bash. "
    "2. Use the add tool to add 2 and 40. "
    "Then reply with both results in one short message."
)


def log(message):
    print(f"==> {message}", file=sys.stderr, flush=True)


def die(message):
    sys.exit(f"error: {message}")


def resource_arn(resource):
    # Older builds of the service call it `arn`.
    return resource.get("resource_arn") or resource.get("arn")


class Aws:
    """The AWS CLI as the profile. Writes are printed instead of made under --dry-run."""

    MISSING = (
        "NoSuchEntity",
        "ResourceNotFoundException",
        "RepositoryNotFoundException",
        "ImageNotFoundException",
    )

    def __init__(self, args):
        self.args = args

    def _run(self, command):
        base = ["aws", "--output", "json", "--region", self.args.region]
        if self.args.profile:
            base += ["--profile", self.args.profile]
        return subprocess.run(base + command, capture_output=True, text=True)

    def read(self, *command, missing_ok=False, missing=()):
        """`missing` adds messages that mean the resource is not there, beyond MISSING's codes."""
        result = self._run(list(command))
        if result.returncode != 0:
            if missing_ok and any(code in result.stderr for code in (*self.MISSING, *missing)):
                return None
            die(f"aws {' '.join(command[:2])} failed: {result.stderr.strip()}")
        return json.loads(result.stdout) if result.stdout.strip() else {}

    def read_text(self, *command):
        result = self._run(list(command))
        if result.returncode != 0:
            die(f"aws {' '.join(command[:2])} failed: {result.stderr.strip()}")
        return result.stdout

    def write(self, *command):
        """Run a write, and return its result. Under --dry-run, print it and return None."""
        if self.args.dry_run:
            print("DRY_RUN: aws " + " ".join(_short(part) for part in command), file=sys.stderr)
            return None
        return self._run(list(command))


def _short(part):
    return part if len(part) <= 120 else part[:117] + "..."


def _canonical(document):
    if isinstance(document, str):
        document = json.loads(document)
    return json.dumps(document, sort_keys=True)


# --- setup ---------------------------------------------------------------------------------


def stack_missing(name):
    """CloudFormation answers a ValidationError with this message for a stack that is not there."""
    return f"Stack with id {name} does not exist"


def stack(aws, name):
    """The stack's outputs and parameters, or None when there is no stack."""
    got = aws.read(
        "cloudformation", "describe-stacks", "--stack-name", name,
        missing_ok=True, missing=(stack_missing(name),),
    )
    if got is None:
        return None
    found = got["Stacks"][0]
    if found["StackStatus"] == "ROLLBACK_COMPLETE":
        die(
            f"stack {name} failed its first create and cannot be updated; delete it with "
            f"`aws cloudformation delete-stack --stack-name {name}` and run setup again"
        )
    return {
        "outputs": {item["OutputKey"]: item["OutputValue"] for item in found.get("Outputs", [])},
        "parameters": {
            item["ParameterKey"]: item.get("ParameterValue", "") for item in found.get("Parameters", [])
        },
    }


def deploy(aws, name, template, parameters=None):
    command = [
        "cloudformation", "deploy", "--stack-name", name, "--template-file", str(template),
        "--capabilities", "CAPABILITY_IAM", "CAPABILITY_NAMED_IAM", "--no-fail-on-empty-changeset",
    ]
    if parameters:
        command += ["--parameter-overrides", *(f"{key}={value}" for key, value in parameters.items())]
    log(f"deploying stack {name} from {template.name}")
    result = aws.write(*command)
    if result is None or result.returncode == 0:
        return
    events = aws.read(
        "cloudformation", "describe-stack-events", "--stack-name", name,
        missing_ok=True, missing=(stack_missing(name),),
    )
    for event in (events or {}).get("StackEvents", [])[:40]:
        if event["ResourceStatus"].endswith("_FAILED"):
            print(
                f"  {event['LogicalResourceId']}: {event['ResourceStatus']}: "
                f"{event.get('ResourceStatusReason', '')}",
                file=sys.stderr,
            )
    die(f"stack {name} did not deploy: {result.stderr.strip()}")


def refuse_unmanaged(aws):
    """Stop before the account stack's first deploy collides with resources made outside it."""
    found = [
        f"IAM role {role}" for role in (SESSION_ROLE, RUNTIME_ROLE)
        if aws.read("iam", "get-role", "--role-name", role, missing_ok=True)
    ]
    if aws.read("ecr", "describe-repositories", "--repository-names", ECR_REPO, missing_ok=True):
        found.append(f"ECR repository {ECR_REPO}")
    runtimes = aws.read("bedrock-agentcore-control", "list-agent-runtimes").get("agentRuntimes", [])
    found += [
        f"AgentCore Runtime {item['agentRuntimeId']}" for item in runtimes
        if item["agentRuntimeName"] == RUNTIME_NAME
    ]
    if found:
        die(
            f"stack {ACCOUNT_STACK} would create resources that already exist outside "
            f"CloudFormation: {', '.join(found)}. Delete them first"
        )


def tool_runner_image(aws, args, current):
    """The image the runtime runs. `current` is the account stack's ImageUri, if it has one."""
    if args.image:
        return args.image
    if args.skip_image:
        if not current:
            die("--skip-image needs a runtime to keep the image of, and there is none yet")
        return current

    tag = image_tag(args)
    image = f"{aws.account}.dkr.ecr.{args.region}.amazonaws.com/{ECR_REPO}:{tag}"
    if not args.rebuild and aws.read(
        "ecr", "describe-images", "--repository-name", ECR_REPO,
        "--image-ids", f"imageTag={tag}", missing_ok=True,
    ):
        log(f"image {tag} is already pushed; image/ and Amazon Linux 2023 have not changed")
        return image
    if args.dry_run:
        print(f"DRY_RUN: docker buildx build and push {image}", file=sys.stderr)
        return image
    log(f"building and pushing {image}")
    build_and_push(aws, args, image)
    return image


def image_files(args):
    """The files the image is built from, by their names in the build context."""
    if args.s3_mounts:
        return {**IMAGE_FILES, "Dockerfile": S3_DOCKERFILE}
    return IMAGE_FILES


def ca_source_digest(args):
    """The current digest of CA_SOURCE_IMAGE, as its registry reports it."""
    if shutil.which("docker") is None:
        if args.dry_run:
            return "unknown"
        die("docker not found; it is needed to build the tool runner image")
    found = subprocess.run(
        ["docker", "buildx", "imagetools", "inspect", CA_SOURCE_IMAGE],
        capture_output=True,
        text=True,
    )
    for line in found.stdout.splitlines():
        if line.startswith("Digest:"):
            return line.split(":", 1)[1].strip()
    die(f"could not read the digest of {CA_SOURCE_IMAGE}: {found.stderr.strip()}")


def image_tag(args):
    """A tag named for what the image is built from, so it is rebuilt only when that changes:
    the files, and the Amazon Linux 2023 image the Dockerfile copies the CA bundle from.

    The S3 image's tag also covers stage-mountpoint.py, which pins what goes into mountpoint/.
    """
    files = image_files(args)
    if args.s3_mounts:
        files = {**files, "stage-mountpoint.py": STAGE_MOUNTPOINT}
    digest = hashlib.sha256()
    for name, path in sorted(files.items()):
        if not path.is_file():
            die(f"{path} is missing; it is needed to build the tool runner image")
        if path == IMAGE_BINARY:
            check_build(path)
            if args.s3_mounts:
                check_tool_user(path)
        digest.update(name.encode() + b"\0" + path.read_bytes())
    digest.update(b"ca-source\0" + ca_source_digest(args).encode())
    return f"{'s3' if args.s3_mounts else 'bin'}-{digest.hexdigest()[:12]}"


def check_tool_user(binary):
    """Refuse a build that predates `--tool-user` for the S3 image, whose entrypoint passes it:
    such a build refuses the argument and does not start, so the runtime would run no session."""
    if TOOL_USER_FLAG not in binary.read_bytes():
        die(
            f"{binary} predates --tool-user, which the S3 image's entrypoint passes, so the image "
            "would not start. --s3-mounts needs a tool runner build from this release or later"
        )


def build_and_push(aws, args, image):
    if shutil.which("docker") is None:
        die("docker not found; it is needed to build the tool runner image")

    def docker(*command, **kwargs):
        if subprocess.run(["docker", *command], **kwargs).returncode != 0:
            die(f"docker {command[0]} failed; see its output above")

    with tempfile.TemporaryDirectory() as stage:
        for name, path in image_files(args).items():
            shutil.copy2(path, Path(stage) / name)
        os.chmod(Path(stage) / "cma-tool-runner", 0o755)
        os.mkdir(Path(stage) / "workspace")
        if args.s3_mounts:
            staged = subprocess.run([sys.executable, "-I", str(STAGE_MOUNTPOINT), stage])
            if staged.returncode != 0:
                die("stage-mountpoint.py could not stage Mountpoint for Amazon S3; see its output")
        # --pull, so the CA bundle comes from the latest Amazon Linux 2023 image, not a cached one.
        docker(
            "buildx", "build", "--pull", "--platform", "linux/arm64", "--load", "-t", image, stage
        )
    registry = image.split("/", 1)[0]
    password = aws.read_text("ecr", "get-login-password")
    docker("login", "--username", "AWS", "--password-stdin", registry, input=password, text=True)
    docker("push", image)


def setup(aws, args):
    log(f"account {aws.account}, region {args.region}, trusting {SERVICE_PRINCIPAL}")
    stack(aws, GATEWAY_STACK)  # refuses a stack that cannot be updated
    deploy(aws, GATEWAY_STACK, GATEWAY_TEMPLATE)
    gateway_arn = ((stack(aws, GATEWAY_STACK) or {}).get("outputs", {})).get(
        "GatewayArn", f"<new {GATEWAY_STACK}>"
    )
    parameters = {
        "RepositoryName": ECR_REPO,
        "RuntimeName": RUNTIME_NAME,
        "GatewayArn": gateway_arn,
    }
    account = stack(aws, ACCOUNT_STACK)
    # An existing stack keeps its role's name, so the update does not replace the role.
    parameters["SessionRoleName"] = (
        SESSION_ROLE if account is None
        else account["parameters"].get("SessionRoleName", SESSION_ROLE)
    )
    if account is None:
        refuse_unmanaged(aws)
        # The image is pushed to the stack's repository, so the first deploy has no runtime.
        deploy(aws, ACCOUNT_STACK, ACCOUNT_TEMPLATE, {**parameters, "ImageUri": ""})
    image = tool_runner_image(aws, args, (account or {}).get("parameters", {}).get("ImageUri"))
    # A V2 runtime takes a few minutes to become ready, and the deploy waits for it.
    deploy(aws, ACCOUNT_STACK, ACCOUNT_TEMPLATE, {**parameters, "ImageUri": image})
    if args.dry_run:
        return None
    resources = existing(aws, args)
    print()
    print(f"Session role:  {resources['role_arn']}")
    print(f"Image:         {image}")
    print(f"Runtime:       {resources['runtime_arn']}")
    print(f"Gateway:       {resources['gateway_arn']}")
    return resources


def existing(aws, args):
    """The resources setup made, read from its stacks' outputs."""
    account = stack(aws, ACCOUNT_STACK)
    if account is None or "RuntimeArn" not in account["outputs"]:
        die(f"stack {ACCOUNT_STACK} has no runtime; run setup first")
    gateway = stack(aws, GATEWAY_STACK)
    if gateway is None:
        die(f"no stack {GATEWAY_STACK}; run setup first")
    runtime_arn = account["outputs"]["RuntimeArn"]
    return {
        "role_arn": account["outputs"]["SessionRoleArn"],
        "runtime_arn": runtime_arn,
        "runtime_id": runtime_arn.rsplit("/", 1)[-1],
        "gateway_arn": gateway["outputs"]["GatewayArn"],
    }


# --- smoke ---------------------------------------------------------------------------------


class Api:
    """The CMA API at the region's Bedrock endpoint, SigV4-signed as the profile, with curl."""

    def __init__(self, args):
        self.base = args.endpoint.rstrip("/")
        self.region = args.region
        self.profile = args.profile

    def _credentials(self):
        command = ["aws", "configure", "export-credentials", "--format", "process"]
        if self.profile:
            command += ["--profile", self.profile]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0:
            die(f"cannot export the profile's credentials: {result.stderr.strip()}")
        return json.loads(result.stdout)

    def call(self, method, path, body=None):
        credentials = self._credentials()
        # The secret goes on curl's stdin, not its command line, where `ps` would show it.
        config = [f'user = "{credentials["AccessKeyId"]}:{credentials["SecretAccessKey"]}"']
        if credentials.get("SessionToken"):
            config.append(f'header = "x-amz-security-token: {credentials["SessionToken"]}"')
        command = [
            "curl", "-sS", "-K", "-", "-X", method, f"{self.base}{path}",
            "--aws-sigv4", f"aws:amz:{self.region}:bedrock",
            "-H", "content-type: application/json",
            "-w", "\n%{http_code}",
        ]
        for name, value in ANTHROPIC_HEADERS.items():
            command += ["-H", f"{name}: {value}"]
        if body is not None:
            command += ["--data-binary", json.dumps(body)]
        result = subprocess.run(command, input="\n".join(config) + "\n", capture_output=True, text=True)
        if result.returncode != 0:
            die(f"{method} {path}: curl failed: {result.stderr.strip()}")
        text, _, status = result.stdout.rpartition("\n")
        try:
            answer = json.loads(text) if text.strip() else {}
        except json.JSONDecodeError:
            answer = {"raw": text}
        return int(status), answer

    def ok(self, method, path, body=None):
        status, answer = self.call(method, path, body)
        if not 200 <= status < 300:
            die(f"{method} {path} answered {status}: {json.dumps(answer)}")
        return answer


def agent_body(resources):
    return {
        "model": MODEL,
        "execution_identity": {"type": "aws_role", "role_arn": resources["role_arn"]},
        "mcp_servers": [
            {"type": "aws_agentcore_gateway", "name": MCP_SERVER, "gateway_arn": resources["gateway_arn"]}
        ],
        "tools": [
            {"type": "agent_toolset_20260401", "default_config": {"permission_policy": {"type": "always_allow"}}},
            # An MCP toolset's default is always_ask, which idles the turn on a confirmation.
            {
                "type": "mcp_toolset",
                "mcp_server_name": MCP_SERVER,
                "default_config": {"permission_policy": {"type": "always_allow"}},
            },
        ],
    }


def ensure_agent(api, body):
    # The config is in the name, so a changed gateway or model makes a new agent rather than
    # reusing one that would not match.
    name = "cma smoke " + hashlib.sha256(_canonical(body).encode()).hexdigest()[:8]
    page = None
    while True:
        answer = api.ok("GET", "/agents?limit=100" + (f"&page={page}" if page else ""))
        for agent in answer.get("data", []):
            if agent.get("name") == name and not agent.get("archived_at"):
                log(f"reusing agent {agent['id']} ({name})")
                return agent if resource_arn(agent) else api.ok("GET", f"/agents/{agent['id']}")
        page = answer.get("next_page")
        if not page:
            break
    created = api.ok("POST", "/agents", {"name": name, **body})
    log(f"created agent {created['id']} ({name})")
    return created


def summarize(event):
    kind = event.get("type", "?")
    if kind in ("agent.tool_use", "agent.mcp_tool_use", "agent.custom_tool_use"):
        server = f"{event['mcp_server_name']}/" if event.get("mcp_server_name") else ""
        permission = event.get("evaluated_permission")
        permission = f" [{permission}]" if permission and permission != "allow" else ""
        return f"{kind}: {server}{event.get('name')} {json.dumps(event.get('input'))}{permission}"
    if kind == "session.status_idle" and event.get("stop_reason"):
        return f"{kind}: {json.dumps(event['stop_reason'])}"
    if kind.endswith("tool_result"):
        error = " (error)" if event.get("is_error") else ""
        return f"{kind}{error}: {_text(event.get('content'))}"
    if kind in ("agent.message", "user.message"):
        return f"{kind}: {_text(event.get('content'))}"
    if kind == "session.error":
        return f"{kind}: {json.dumps(event.get('error', event))}"
    return kind


def _text(content):
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        text = " ".join(
            part.get("text", json.dumps(part)) if isinstance(part, dict) else str(part)
            for part in content
        )
    else:
        text = json.dumps(content)
    text = " ".join(text.split())
    return text if len(text) <= 400 else text[:397] + "..."


def verdict(events):
    uses = {event["id"]: event for event in events if event.get("type") in ("agent.tool_use", "agent.mcp_tool_use")}
    results = {}
    for event in events:
        if event.get("type", "").endswith("tool_result"):
            use_id = event.get("tool_use_id") or event.get("mcp_tool_use_id")
            results[use_id] = event
    checks = []

    def ran(predicate):
        for use_id, use in uses.items():
            if predicate(use):
                result = results.get(use_id)
                return result is not None and not result.get("is_error")
        return False

    checks.append(("bash ran in the AgentCore container", ran(lambda use: use.get("name") == "bash")))
    checks.append(("add ran through the gateway", ran(lambda use: use.get("type") == "agent.mcp_tool_use")))
    checks.append(("the turn ended idle", any(event.get("type") == "session.status_idle" for event in events)))
    checks.append(("no session.error", not any(event.get("type") == "session.error" for event in events)))
    return checks


def runtime_log(aws, args, resources, since_ms):
    group = f"/aws/bedrock-agentcore/runtimes/{resources['runtime_id']}-DEFAULT"
    got = aws.read(
        "logs", "filter-log-events", "--log-group-name", group,
        "--start-time", str(since_ms), "--limit", "60", missing_ok=True,
    )
    print(f"\n--- the container's log ({group}) ---")
    if not got or not got.get("events"):
        print("(nothing; the container may never have started)")
        return
    for event in got["events"]:
        print(event["message"].rstrip()[:400])


def run_turn(api, args, session_id, text):
    """Send one message and print each event of the turn until the session stops working."""
    log("sending the turn")
    api.ok(
        "POST", f"/sessions/{session_id}/events",
        {"events": [{"type": "user.message", "content": [{"type": "text", "text": text}]}]},
    )
    seen, events = set(), []
    deadline = time.time() + args.timeout
    while time.time() < deadline:
        listed = api.ok("GET", f"/sessions/{session_id}/events")
        for event in listed.get("data", []):
            if event["id"] not in seen:
                seen.add(event["id"])
                events.append(event)
                print(f"  {summarize(event)}", flush=True)
        last = events[-1].get("type") if events else None
        if last in ("session.status_idle", "session.status_terminated", "session.error"):
            break
        time.sleep(3)
    else:
        print(f"  (no idle after {args.timeout}s)")
    return events


def report(checks):
    print()
    for description, ok in checks:
        print(f"  {'PASS' if ok else 'FAIL'}  {description}")
    return all(ok for _, ok in checks)


def end_session(api, args, session_id):
    if args.keep_session:
        log(f"keeping session {session_id}")
        return
    status, answer = api.call("DELETE", f"/sessions/{session_id}")
    def running(status, answer):
        return status == 400 and "while it is running" in json.dumps(answer)

    if running(status, answer):
        # A session still in a turn, such as one waiting on a tool runner that never connected,
        # cannot be deleted until the turn is interrupted.
        api.call("POST", f"/sessions/{session_id}/events", {"events": [{"type": "user.interrupt"}]})
        deadline = time.time() + 30
        while running(status, answer) and time.time() < deadline:
            time.sleep(2)
            status, answer = api.call("DELETE", f"/sessions/{session_id}")
    log(f"deleted session {session_id} ({status})" if status < 300 else
        f"could not delete session {session_id}: {status} {json.dumps(answer)}")


def smoke(aws, args, resources):
    api = Api(args)
    agent_id = ensure_agent(api, agent_body(resources))["id"]
    started_ms = int(time.time() * 1000)
    session = api.ok(
        "POST", "/sessions",
        {"agent": agent_id, "environment_id": resources["runtime_arn"]},
    )
    session_id = session["id"]
    log(f"created session {session_id} on {resources['runtime_arn']}")
    passed = False
    try:
        events = run_turn(api, args, session_id, TURN)
        passed = report(verdict(events))
        if not passed:
            runtime_log(aws, args, resources, started_ms)
    finally:
        end_session(api, args, session_id)
    print(f"\n{'PASSED' if passed else 'FAILED'}: agent {agent_id}, session {session_id}")
    return passed


# --- self-hosted ---------------------------------------------------------------------------


SELF_HOSTED_TURN = (
    "Run `uname -a && hostname && whoami && pwd` with bash, "
    "then reply with its output in one short message."
)


def default_runner():
    """The build in bin/ for this machine, or None when there is none."""
    system, machine = platform.system(), platform.machine().lower()
    if system == "Darwin":
        name = "cma-tool-runner-macos"
    elif system == "Linux" and machine in ("x86_64", "amd64"):
        name = "cma-tool-runner-linux-x86_64"
    elif system == "Linux" and machine in ("aarch64", "arm64"):
        name = "cma-tool-runner-linux-arm64"
    else:
        return None
    return HERE / "bin" / name


def check_build(binary):
    """Refuse a build in bin/ whose sha256 is not the one BUILD-INFO lists for it.

    A copy left from an older bundle, or one changed after it was built, would otherwise run
    without anyone noticing. A binary named with --runner is the caller's own and is not checked.
    """
    listed = {}
    for line in (HERE / "bin" / "BUILD-INFO").read_text().splitlines():
        fields = line.split()
        if len(fields) == 2 and len(fields[0]) == 64:
            listed[fields[1]] = fields[0]
    expected = listed.get(binary.name)
    if expected is None:
        die(f"BUILD-INFO lists no sha256 for {binary.name}, so it is not a build this script came with")
    actual = hashlib.sha256(binary.read_bytes()).hexdigest()
    if actual != expected:
        die(
            f"{binary} is not the build BUILD-INFO lists (its sha256 is {actual}, not {expected}); "
            "use the builds this script came with, or pass --runner PATH"
        )


class LocalRunner:
    """The tool runner on this machine, started in its self-hosted mode.

    It takes the activation on stdin and listens on nothing. It connects out to CMA signing as the
    profile, and logs to a file that is printed if the turn fails.
    """

    def __init__(self, args):
        self.args = args
        self.process = None
        self.log_path = None
        self.workspace = Path(tempfile.mkdtemp(prefix="cma-self-hosted-"))

    def start(self, activation):
        """Start the runner with `activation`, the JSON `activate` that CMA would send."""
        binary = Path(self.args.runner).resolve() if self.args.runner else default_runner()
        if binary is None:
            die("there is no tool runner build in bin/ for this machine; pass --runner PATH")
        if not binary.is_file():
            die(f"no tool runner binary at {binary}")
        if not self.args.runner:
            check_build(binary)
        self.log_path = self.workspace.parent / f"{self.workspace.name}.log"
        env = {
            **os.environ,
            "AWS_REGION": self.args.region,
            "RUST_LOG": os.environ.get("RUST_LOG", "info"),
            # The log is a file a person reads, not a terminal, so ask for text.
            "CMA_TOOL_RUNNER_LOG_FORMAT": "text",
        }
        if self.args.profile:
            env["AWS_PROFILE"] = self.args.profile
        log(f"starting {binary.name} self-hosted; its log is {self.log_path}")
        with open(self.log_path, "wb") as output:
            self.process = subprocess.Popen(
                [str(binary), "self-hosted"], env=env, stdin=subprocess.PIPE, stdout=output,
                stderr=subprocess.STDOUT, cwd=self.workspace,
            )
        self.process.stdin.write(json.dumps(activation).encode())
        self.process.stdin.close()
        # A refused activation exits at once. A runner that is still up has started dialing.
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            return
        self.print_log()
        die(f"the tool runner exited with {self.process.returncode}")

    def wait_connected(self, timeout=30):
        """True once the runner logs its connection, None when its log is not ours to read."""
        if self.log_path is None:
            return None
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.process is not None and self.process.poll() is not None:
                return False
            # The tool runner's own log line.
            if "connected to the relay" in self.log_path.read_text(errors="replace"):
                return True
            time.sleep(0.5)
        return False

    def print_log(self):
        if self.log_path is None or not self.log_path.exists():
            return
        print(f"\n--- the tool runner's log ({self.log_path}) ---")
        for line in self.log_path.read_text(errors="replace").splitlines()[-60:]:
            print(line[:400])

    def stop(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
        if self.process is not None:
            shutil.rmtree(self.workspace, ignore_errors=True)


def project_of(agent):
    """The project ARN and id of the agent's project. An agent's ARN is its project's ARN
    followed by `/agent/{id}`."""
    project_arn = resource_arn(agent).rsplit("/", 2)[0]
    return project_arn, project_arn.rsplit("/", 1)[-1]


def relay_endpoint(args):
    """Where the tool runner connects: the endpoint's origin, under `/anthropic`."""
    if args.relay:
        return args.relay.rstrip("/")
    base = args.endpoint.rstrip("/")
    return base[: -len("/v1")] if base.endswith("/v1") else base


def self_hosted(aws, args):
    api = Api(args)
    role_arn = ((stack(aws, ACCOUNT_STACK) or {}).get("outputs", {})).get("SessionRoleArn")
    if role_arn is None:
        die(f"no stack {ACCOUNT_STACK}; run setup first")
    runner = LocalRunner(args)
    session_id, passed = None, False
    try:
        agent = ensure_agent(
            api,
            {
                "model": MODEL,
                "execution_identity": {"type": "aws_role", "role_arn": role_arn},
                "tools": [{"type": "agent_toolset_20260401", "default_config": {"permission_policy": {"type": "always_allow"}}}],
            },
        )
        project_arn, _ = project_of(agent)
        environment_id = f"{project_arn}/anthropic-self-hosted"
        session = api.ok(
            "POST", "/sessions",
            {"agent": agent["id"], "environment_id": environment_id},
        )
        session_id = session["id"]
        log(f"created session {session_id} on {environment_id}")

        # The service builds the activation, because only it can mint the attachment token the
        # relay requires. The runner is activated before the turn, so it is connected when the
        # first call arrives. The token goes to the runner on stdin and is never logged.
        activation = api.ok(
            "POST", f"/sessions/{session_id}/bedrock/attachment",
            {"workspace_directory": str(runner.workspace)},
        )
        if args.relay:
            activation["endpoint"] = relay_endpoint(args)
        endpoint = activation["endpoint"]
        runner.start(activation)
        connected = runner.wait_connected()
        if connected is False:
            log(f"the tool runner has not connected to {endpoint}; sending the turn anyway")
        elif connected:
            log(f"the tool runner connected to {endpoint}")

        events = run_turn(api, args, session_id, SELF_HOSTED_TURN)
        results = [
            event for event in events
            if event.get("type", "").endswith("tool_result") and not event.get("is_error")
        ]
        host = socket.gethostname()
        checks = [
            ("the tool runner connected to CMA", connected is not False),
            ("bash ran and answered", bool(results)),
            (
                f"the command ran on this host ({host})",
                any(host.split(".")[0] in _text(event.get("content")) for event in results),
            ),
            ("the turn ended idle", any(event.get("type") == "session.status_idle" for event in events)),
            ("no session.error", not any(event.get("type") == "session.error" for event in events)),
        ]
        passed = report(checks)
        if not passed:
            runner.print_log()
    finally:
        if session_id:
            end_session(api, args, session_id)
        runner.stop()
    print(f"\n{'PASSED' if passed else 'FAILED'}: session {session_id}")
    return passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", nargs="?", choices=["all", "setup", "smoke", "self-hosted"], default="all"
    )
    parser.add_argument("--profile", help="the AWS profile of the account to set up")
    parser.add_argument("--region", default=DEFAULT_REGION, choices=REGIONS)
    parser.add_argument(
        "--endpoint", help="the CMA API's /anthropic/v1 base URL (default: the region's Bedrock endpoint)"
    )
    parser.add_argument("--dry-run", action="store_true", help="read, and print the writes")
    image = parser.add_mutually_exclusive_group()
    image.add_argument("--image", help="use this tool runner image instead of building one")
    image.add_argument("--skip-image", action="store_true", help="keep the runtime's image")
    image.add_argument("--rebuild", action="store_true", help="build the image even if it is pushed")
    parser.add_argument(
        "--s3-mounts", action="store_true",
        help="build the image that can mount a session's S3 folders (image/Dockerfile.s3-mounts)",
    )
    parser.add_argument("--keep-session", action="store_true", help="do not delete the session")
    parser.add_argument("--timeout", type=int, default=300, help="seconds to wait for the turn")
    parser.add_argument(
        "--runner", help="self-hosted: the tool runner binary to start (default: this machine's in bin/)"
    )
    parser.add_argument("--relay", help="self-hosted: where the runner connects, if not the endpoint's origin")
    args = parser.parse_args()
    args.endpoint = args.endpoint or f"https://bedrock.{args.region}.amazonaws.com/anthropic/v1"
    if args.s3_mounts and (args.image or args.skip_image):
        die("--s3-mounts builds the image, so it does not go with --image or --skip-image")

    aws = Aws(args)
    identity = aws.read("sts", "get-caller-identity")
    aws.account = identity["Account"]
    # The API accepts only IAM role credentials. Check before `setup`, so an IAM user fails here
    # and not after minutes of stack deploys.
    if args.action != "setup" and ":assumed-role/" not in identity["Arn"]:
        die(
            f"the profile signs as {identity['Arn']}, which is not an IAM role. The API accepts "
            "only role credentials, so the turn would be refused with 403. Use a profile for a "
            "role (an SSO profile, or one with role_arn), or run only `setup` with this one."
        )

    if args.action == "self-hosted":
        if args.dry_run:
            log("--dry-run: not running the turn")
            return
        sys.exit(0 if self_hosted(aws, args) else 1)

    resources = setup(aws, args) if args.action in ("all", "setup") else existing(aws, args)
    if args.action in ("all", "smoke"):
        if args.dry_run:
            log("--dry-run: not running the turn")
            return
        sys.exit(0 if smoke(aws, args, resources) else 1)


if __name__ == "__main__":
    main()
