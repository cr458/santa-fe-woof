#!/usr/bin/env python3
"""Mint temporary (~1 h) Source Cooperative STS credentials without printing permanent keys.

Writes a JSON file or shell exports suitable for passing to ephemeral Colab/RunPod VMs,
so the permanent service-account API key never leaves the orchestrator host.
"""
import argparse
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

DEFAULT_ENV = Path.home() / ".config" / "source-coop" / "env"


def load_env_file(path: Path) -> dict[str, str]:
    env = os.environ.copy()
    for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_PROFILE"):
        env.pop(k, None)
    if path.exists():
        for raw in path.read_text().splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith("unset "):
                continue
            if line.startswith("export "):
                line = line[len("export "):]
            if "=" in line:
                k, v = line.split("=", 1)
                v = v.strip().strip('"').strip("'")
                env[k.strip()] = v
    env.setdefault("AWS_ENDPOINT_URL_S3", "https://data.source.coop")
    env.setdefault("AWS_ENDPOINT_URL_STS", "https://data.source.coop/.sts")
    env.setdefault("AWS_REGION", "us-west-2")
    return env


def mint_sts(session_name: str = "sf-woof-worker", env_file: Path = DEFAULT_ENV) -> dict[str, str]:
    env = load_env_file(env_file)
    role = env.get("AWS_ROLE_ARN")
    tok = env.get("AWS_WEB_IDENTITY_TOKEN_FILE")
    sts_ep = env.get("AWS_ENDPOINT_URL_STS", "https://data.source.coop/.sts")
    if not role or not tok:
        raise RuntimeError(f"Missing AWS_ROLE_ARN or AWS_WEB_IDENTITY_TOKEN_FILE in {env_file}")
    tok_val = Path(tok).read_text().strip()
    import boto3
    from botocore import UNSIGNED
    from botocore.config import Config

    sts = boto3.client(
        "sts",
        endpoint_url=sts_ep,
        region_name=env.get("AWS_REGION", "us-west-2"),
        config=Config(signature_version=UNSIGNED),
    )
    creds = sts.assume_role_with_web_identity(
        RoleArn=role,
        RoleSessionName=session_name,
        WebIdentityToken=tok_val,
    )["Credentials"]
    exp = creds["Expiration"]
    exp_str = exp.isoformat() if hasattr(exp, "isoformat") else str(exp)
    return {
        "AWS_ACCESS_KEY_ID": creds["AccessKeyId"],
        "AWS_SECRET_ACCESS_KEY": creds["SecretAccessKey"],
        "AWS_SESSION_TOKEN": creds["SessionToken"],
        "AWS_ENDPOINT_URL_S3": env.get("AWS_ENDPOINT_URL_S3", "https://data.source.coop"),
        "AWS_REGION": env.get("AWS_REGION", "us-west-2"),
        "EXPIRATION": exp_str,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session-name", default="sf-woof-worker")
    ap.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    ap.add_argument("--out-json", type=Path, help="Write chmod-600 JSON file instead of stdout")
    ap.add_argument("--out-sh", type=Path, help="Write chmod-600 shell exports instead of stdout")
    args = ap.parse_args()
    creds = mint_sts(args.session_name, args.env_file)
    if args.out_json:
        args.out_json.write_text(json.dumps(creds, indent=2) + "\n")
        os.chmod(args.out_json, stat.S_IRUSR | stat.S_IWUSR)
        print(f"Wrote temporary STS JSON to {args.out_json} (expires {creds['EXPIRATION']})")
    elif args.out_sh:
        lines = [f"export {k}='{v}'" for k, v in creds.items() if k != "EXPIRATION"]
        args.out_sh.write_text("\n".join(lines) + "\n")
        os.chmod(args.out_sh, stat.S_IRUSR | stat.S_IWUSR)
        print(f"Wrote temporary STS env to {args.out_sh} (expires {creds['EXPIRATION']})")
    else:
        print(json.dumps({"ok": True, "expiration": creds["EXPIRATION"]}))


if __name__ == "__main__":
    main()
