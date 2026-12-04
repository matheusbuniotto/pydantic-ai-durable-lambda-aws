# CMA on AgentCore: account setup and smoke test

`cma-env.py` sets up an AWS account so that Claude Managed Agents sessions on Bedrock can run
tools in an AgentCore Runtime in that account and call an AgentCore Gateway. It works in
us-east-1, us-east-2, and us-west-2. Pass `--region` for a region other than us-west-2.
It then runs one turn that uses both and prints a PASS or FAIL for each step.

## Before you start

- Install the AWS CLI v2, curl 7.75 or newer, Python 3.9 or newer, and docker with buildx. If
  you cannot run docker, build and push the image another way and pass its URI with `--image`
  (see "What is in `image/`").
- Configure an AWS CLI profile for the account, with permission to deploy CloudFormation stacks
  that create named IAM roles, ECR, Lambda, and AgentCore (`bedrock-agentcore-control`)
  resources. The profile must be for an IAM role, such as an SSO profile or one with
  `role_arn`, because `smoke` and `self-hosted` call the API as the profile and the API refuses
  IAM users. The script checks this before it deploys anything.

## Run it

```bash
python3 -I cma-env.py --profile my-account --dry-run   # shows what it would deploy
python3 -I cma-env.py --profile my-account             # deploys everything, then runs a turn
python3 -I cma-env.py --profile my-account smoke       # runs another turn on what exists
```

`setup` deploys two CloudFormation stacks. `cma-env-gateway` comes from `gateway.yaml` and holds
an AgentCore Gateway with one Lambda tool. `cma-env` comes from `cma-account.yaml`, which is the
template from the account setup instructions, and holds the session role, the tool runner's role, its
ECR repository, and its AgentCore Runtime. The script builds and pushes the tool runner image
between two deploys of `cma-env`, because the runtime needs an image in the stack's repository.

Running it again is safe. A deploy with nothing changed does nothing. The header of `cma-env.py`
lists every option.

The session role, `ClaudeManagedAgentsSessionRole`, trusts only Bedrock's service
principal, `bedrock.amazonaws.com`, and only for sessions in your own account. It carries the tag
`ManagedAgentsExecutionRole=enabled`, which every session role must have.

## Run a tool runner on your own machine

`self-hosted` runs a turn on a tool runner on the machine you run the script on, instead of
AgentCore. It needs only the session role that `setup` creates, and no docker:

```bash
python3 -I cma-env.py --profile my-account self-hosted
```

It starts this machine's build from `bin/` as `cma-tool-runner self-hosted`, with the session's
activation on stdin. The tool runner listens on nothing and connects out to CMA signing as the
profile. Pass `--runner PATH` to start another binary.

## What is in `bin/`

The tool runner, the process that connects out to CMA and runs a session's tool calls. There is
one build for each platform:

- `cma-tool-runner-linux-arm64` and `cma-tool-runner-linux-x86_64`, for any Linux with glibc
  2.28 or newer.
- `cma-tool-runner-macos`, a universal binary for Apple silicon and Intel Macs. It has an ad-hoc
  signature and is not notarized, so macOS blocks it after a download until you run
  `xattr -d com.apple.quarantine cma-tool-runner-macos`.

The first argument names the mode, and a bare run prints usage and exits:

- `agentcore` serves AgentCore's `/ping` and `/invocations` on `CMA_TOOL_RUNNER_BIND`. It is
  for an AgentCore image only, because nothing but AgentCore's invoke path should reach that
  port, and the AgentCore image's entrypoint passes it.
- `self-hosted` reads one activation, the JSON `activate` request, from stdin. It dials CMA and
  listens on nothing.

`BUILD-INFO` has the commit, date, and sha256 of each build. `LICENSE` and `NOTICE`, next to this
README, are the tool runner's license and notice. `THIRD-PARTY-NOTICES` lists the open-source
software in the binaries and the image, with its license texts. The image has all three in
`/opt/cma/`.

AgentCore runs Linux ARM64 containers only, so the AgentCore image always uses
`cma-tool-runner-linux-arm64`. The other builds are for running the tool runner on your own
machines.

## What is in `image/`

- `Dockerfile` builds the AgentCore container. It only copies files, so it builds on an x86
  machine without emulation.
- `Dockerfile.s3-mounts` builds the AgentCore container that can mount a session's S3 folders.
  See "Build the image that can mount S3 folders".
- `stage-mountpoint.py` downloads Mountpoint for Amazon S3 and libfuse2 for
  `Dockerfile.s3-mounts`, and checks each against a pinned SHA-256.

The tool runner checks server certificates against the system's CA bundle, and the slim base
image has none. Both Dockerfiles copy Amazon Linux 2023's bundle from the latest
`public.ecr.aws/amazonlinux/amazonlinux:2023` image when you build, so a root that Amazon Linux
stops trusting leaves your image at its next build. The copy runs nothing, so the build still
needs no emulation.

The script builds and pushes this image for you. To build it yourself, copy `Dockerfile`,
`LICENSE`, `NOTICE`, `THIRD-PARTY-NOTICES`, and
`bin/cma-tool-runner-linux-arm64` (renamed to `cma-tool-runner`) to an empty directory, add an
empty `workspace/` directory, and run
`docker buildx build --pull --platform linux/arm64 --load -t cma-tool-runner .`. `--pull` makes
Docker fetch the latest Amazon Linux 2023 image, not use an older copy it cached. Then pass the
pushed URI with `--image`.

## Build the image that can mount S3 folders

A session's S3 folders and files (`s3_mount` and `s3_object` entries, in the customer guides'
`s3-folders-and-files.md`) are put in place only by an image built from
`image/Dockerfile.s3-mounts`, on a runtime on platform version V2, which `cma-account.yaml`
creates by default. `--s3-mounts` builds and pushes that image in place of the default one:

```bash
python3 -I cma-env.py --profile my-account --s3-mounts
```

Without `--s3-mounts`, the script builds the same image, with the same tag, as before. The S3
image:

- adds Mountpoint for Amazon S3 1.25.0 and Debian bookworm's libfuse2 2.9.9, which
  `image/stage-mountpoint.py` downloads and refuses unless each one's SHA-256 is the one it pins.
  It keeps the downloads in `CMA_IMAGE_CACHE`, or `~/.cache/cma-tool-runner-image`, and checks
  them again on every use. Their license texts are in the image under
  `/usr/share/doc/cma-mountpoint/`.
- starts as root and runs `cma-tool-runner agentcore --tool-user=65534:65534`. Before it runs
  anything for a session, the tool runner drops to user 65534 for good. A mount process stays
  root only until the session's folders are mounted, and Mountpoint serves each mount as user
  65533.
- is tagged `s3-` and a hash of the files it is built from, `stage-mountpoint.py` included.

It needs a tool runner build from this release or later. The builds in `bin/` dated 2026-11-07
(see `BUILD-INFO`) predate `--tool-user`: such a build refuses the argument and does not start,
so a runtime on the image would run no session. `--s3-mounts` refuses a build that has no
`--tool-user`. The smoke turn names no S3 entry, so it checks that the image starts and runs a
session's tools, not that it mounts.

The script gives the tool runner role no S3 access. Deploy `cma-account.yaml` with `S3Bucket`
for the session-scoped S3 policy in the customer guides. A later `setup` keeps the stack's value.

To build it yourself, copy `Dockerfile.s3-mounts` (renamed to `Dockerfile`), `LICENSE`,
`NOTICE`, `THIRD-PARTY-NOTICES`, and a `cma-tool-runner-linux-arm64` that takes `--tool-user`
(renamed to `cma-tool-runner`) to an empty directory, add an empty `workspace/` directory, run
`python3 -I image/stage-mountpoint.py DIR` on it, and run
`docker buildx build --pull --platform linux/arm64 --load -t cma-tool-runner .` there. Then pass
the pushed URI with `--image`.

## If the turn fails

The script prints the container's CloudWatch log when any check fails. Send us that output along
with the session ID from the last line.
