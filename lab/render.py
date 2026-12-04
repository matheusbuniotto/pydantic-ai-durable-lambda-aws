#!/usr/bin/env python3
"""Gera, a partir do AGENTS.md neutro, o arquivo de agente no formato `ant` para o CMA no Bedrock.

Uso:  python3 render.py bundle/demo-analyst build/cma --role-arn arn:aws:iam::182313261298:role/ClaudeManagedAgentsSessionRole
Saída: build/cma/agents/demo-analyst.md  (+ build/cma/agents/tools/*.json)
Só lê e escreve arquivos locais.
"""
import argparse, pathlib, shutil, yaml


def split_frontmatter(text: str):
    assert text.startswith("---\n"), "AGENTS.md precisa de frontmatter"
    _, fm, body = text.split("---\n", 2)
    return yaml.safe_load(fm), body.lstrip("\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bundle")
    ap.add_argument("out")
    ap.add_argument("--role-arn", required=True)
    a = ap.parse_args()
    bundle, out = pathlib.Path(a.bundle), pathlib.Path(a.out)
    fm, body = split_frontmatter((bundle / "AGENTS.md").read_text())
    rt = yaml.safe_load((bundle / "runtimes/cma-bedrock.yaml").read_text())

    (out / "agents/tools").mkdir(parents=True, exist_ok=True)
    for t in fm.get("tools", []):
        shutil.copy(bundle / "tools" / f"{t}.json", out / "agents/tools" / f"{t}.json")

    agent = {
        "name": fm["name"],
        "model": rt["model_map"][fm["model"]["default"]],
        "execution_identity": {"type": "aws_role", "role_arn": a.role_arn},
        "tools": [
            {"type": "agent_toolset_20260401",
             "default_config": {"permission_policy": {"type": rt["permission_policy"]}}},
            "./tools/*.json",  # `ant apply` insere o conteúdo desses arquivos aqui
        ],
        "skills": [{"type": "sandbox_path", "path": rt["skills_path_in_runner"]}],
    }
    text = "---\n" + yaml.safe_dump(agent, sort_keys=False, allow_unicode=True) + "---\n\n" + body
    (out / "agents" / f"{fm['name']}.md").write_text(text)
    print("ok:", out / "agents" / f"{fm['name']}.md")


if __name__ == "__main__":
    main()
