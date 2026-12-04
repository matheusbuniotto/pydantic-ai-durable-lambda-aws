#!/usr/bin/env bash
# Varredura de órfãos do lab agent-paths (SÓ LEITURA). Região us-east-2.
export AWS_PAGER="" ; R=us-east-2 ; A=182313261298
echo "== tagging (owner=matheus)";           aws resourcegroupstaggingapi get-resources --region $R --tag-filters Key=lab,Values=agent-paths --query 'ResourceTagMappingList[].ResourceARN' --output text
echo "== stacks";                             aws cloudformation list-stacks --region $R --query 'StackSummaries[?starts_with(StackName,`agent-paths`) && StackStatus!=`DELETE_COMPLETE`].[StackName,StackStatus]' --output text
echo "== lambda";                             aws lambda list-functions --region $R --query 'Functions[?starts_with(FunctionName,`agentpaths`)].FunctionName' --output text
echo "== log groups";                         aws logs describe-log-groups --region $R --log-group-name-prefix /aws/lambda/agentpaths --query 'logGroups[].logGroupName' --output text
echo "== s3";                                 aws s3api list-buckets --query 'Buckets[?starts_with(Name,`agent-paths-`)].Name' --output text
echo "== iam roles";                          aws iam list-roles --query 'Roles[?starts_with(RoleName,`agentpaths-`) || RoleName==`ClaudeManagedAgentsSessionRole` || RoleName==`CmaSelfHostedToolRunnerRole`].RoleName' --output text
echo "== ecr / agentcore (devem estar vazios)"; aws ecr describe-repositories --region $R --query 'repositories[].repositoryName' --output text; aws bedrock-agentcore-control list-agent-runtimes --region $R --query 'agentRuntimes[].agentRuntimeName' --output text
echo "== CMA agents/sessions (Bedrock)";      python3 - <<'PY'
import sys, pathlib
sys.path.insert(0, "scripts")
try:
    import cma_lab
    api = cma_lab.Api("us-east-2")
    for kind in ("agents", "sessions"):
        s, a = api.call("GET", f"/{kind}?limit=100")
        items = a.get("data", []) if s == 200 else []
        print(kind, s, [(i.get("id"), i.get("name") or i.get("status")) for i in items])
except Exception as e:
    print("não consegui listar CMA:", e)
PY
echo "== runners locais (processos)";         pgrep -af cma-tool-runner || echo "nenhum"
echo "== ordem de custo (mês corrente)";      aws ce get-cost-and-usage --region us-east-1 --time-period Start=$(date +%Y-%m-01),End=$(date -d tomorrow +%F) --granularity MONTHLY --metrics UnblendedCost --query 'ResultsByTime[0].Total.UnblendedCost.Amount' --output text
