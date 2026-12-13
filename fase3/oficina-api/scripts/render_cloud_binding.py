"""Render a cloud TargetGroupBinding offline from explicit Terraform output JSON.

Only oficina-dev/oficina-prod namespaces are accepted. This validates syntax and
environment consistency, not AWS ownership, target health or a live VPC match.
No credentials, AWS calls, kubectl calls or apply operations are involved.
"""
import argparse
import json
from pathlib import Path
import re
import sys


TARGET_GROUP = re.compile(
    r"arn:aws:elasticloadbalancing:[a-z]{2}(?:-[a-z]+)+-[0-9]:[0-9]{12}:"
    r"targetgroup/(?P<name>[A-Za-z0-9](?:[A-Za-z0-9-]{0,30}[A-Za-z0-9])?)/[0-9a-f]{16}"
)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON keys are not accepted")
        result[key] = value
    return result


def render(outputs, environment, namespace):
    if environment not in {"dev", "prod"} or namespace != "oficina-" + environment:
        raise ValueError("Use the matching explicit oficina-dev/oficina-prod namespace")
    if not isinstance(outputs, dict):
        raise ValueError("Expected a Terraform output JSON object")
    values = {}
    for name in ("environment", "vpc_id", "target_group_arn"):
        item = outputs.get(name)
        if (not isinstance(item, dict) or item.get("sensitive") is not False
                or item.get("type") != "string" or not isinstance(item.get("value"), str)):
            raise ValueError("Expected non-sensitive Terraform string outputs")
        values[name] = item["value"]
    if values["environment"] != environment:
        raise ValueError("Terraform output belongs to another environment")
    if not re.fullmatch(r"vpc-(?:[0-9a-f]{8}|[0-9a-f]{17})", values["vpc_id"]):
        raise ValueError("Malformed VPC ID")
    arn = TARGET_GROUP.fullmatch(values["target_group_arn"])
    if not arn or not arn.group("name").endswith("-" + environment + "-api"):
        raise ValueError("Malformed or foreign-environment API target group ARN")
    return {
        "apiVersion": "elbv2.k8s.aws/v1beta1",
        "kind": "TargetGroupBinding",
        "metadata": {
            "name": "oficina-api", "namespace": namespace,
            "labels": {"app.kubernetes.io/name": "oficina-api", "app.kubernetes.io/part-of": "oficina-ddd",
                       "oficina.fiap.cloud/environment": environment},
        },
        "spec": {
            "targetGroupARN": values["target_group_arn"], "targetType": "ip",
            "vpcID": values["vpc_id"], "serviceRef": {"name": "oficina-api", "port": 8080},
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entry-outputs", type=Path, required=True)
    parser.add_argument("--environment", choices=["dev", "prod"], required=True)
    parser.add_argument("--namespace", required=True)
    args = parser.parse_args()
    try:
        with args.entry_outputs.open("rb") as stream:
            content = stream.read(65537)
        if len(content) > 65536:
            raise ValueError("Output file exceeds the size limit")
        outputs = json.loads(content.decode("utf-8-sig"), object_pairs_hook=unique_object)
        print(json.dumps(render(outputs, args.environment, args.namespace), indent=2))
    except (OSError, ValueError, TypeError):
        print("Cloud binding refused: check explicit output contract, environment and namespace; private input was omitted.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
