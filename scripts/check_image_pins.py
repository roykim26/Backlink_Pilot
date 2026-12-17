"""校验基础镜像摘要固定与 n8n 镜像未固定时的 fail-closed 行为。

检查项：
- docker-compose.yml 中 postgres 固定到审计指定 digest，且不含 :latest；
- apps/api、worker 的 Python 基础镜像、web 的 Node 基础镜像均带 @sha256 摘要；
- n8n 的 N8N_IMAGE 无默认值（留空时 --profile n8n 直接失败），.env.example 不含 :latest。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DIGESTS = {
    "postgres:18-alpine": "sha256:160c9d77c84f677c94b26bd4756374f9e5a482a2d225b727776e4d8ad864bf58",
    "python:3.13-slim": "sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7",
    "node:24-alpine": "sha256:0b019592717d952c939500c73f855a8441f7b6d0b9ad4b4cdcaf086c7de477c4",
}


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def main() -> int:
    errors: list[str] = []
    checks = 0

    compose = read("docker-compose.yml")
    checks += 1
    if ":latest" in compose:
        errors.append("docker-compose.yml 仍包含 :latest")
    postgres = re.findall(r"^\s*image:\s*(postgres\S+)\s*$", compose, flags=re.M)
    expected_postgres = f"postgres:18-alpine@{DIGESTS['postgres:18-alpine']}"
    checks += 1
    if postgres != [expected_postgres]:
        errors.append(f"docker-compose.yml postgres 镜像应为 {expected_postgres}，实际 {postgres}")
    checks += 1
    if not re.search(r"^\s*image:\s*\$\{N8N_IMAGE:-\}\s*$", compose, flags=re.M):
        errors.append("docker-compose.yml n8n 必须使用无默认值的 ${N8N_IMAGE:-}（未固定时 profile 直接失败）")
    checks += 1
    if re.search(r"N8N_IMAGE:-[^}\s]+", compose):
        errors.append("docker-compose.yml N8N_IMAGE 不得提供默认镜像值")

    for rel in ("apps/api/Dockerfile", "workers/backlink_worker/Dockerfile"):
        text = read(rel)
        froms = re.findall(r"^\s*FROM\s+(\S+)", text, flags=re.M | re.I)
        expected = f"python:3.13-slim@{DIGESTS['python:3.13-slim']}"
        checks += 1
        if not froms or any(item != expected for item in froms):
            errors.append(f"{rel} FROM 应全部为 {expected}，实际 {froms}")

    web = read("apps/web/Dockerfile")
    web_froms = re.findall(r"^\s*FROM\s+(\S+)", web, flags=re.M | re.I)
    expected_node = f"node:24-alpine@{DIGESTS['node:24-alpine']}"
    checks += 1
    if not web_froms or any(item != expected_node for item in web_froms):
        errors.append(f"apps/web/Dockerfile FROM 应全部为 {expected_node}，实际 {web_froms}")

    env_example = read(".env.example")
    checks += 1
    if ":latest" in env_example:
        errors.append(".env.example 仍包含 :latest")
    checks += 1
    if not re.search(r"^N8N_IMAGE=\s*$", env_example, flags=re.M):
        errors.append(".env.example 中 N8N_IMAGE 应为空（启用前由运维显式固定）")

    if errors:
        print(f"IMAGE_PIN_CHECK_FAILED ({len(errors)} issue(s)):")
        for item in errors:
            print(f"  - {item}")
        return 1
    print(f"IMAGE_PIN_CHECK_OK ({checks} checks): postgres/python/node digests pinned, n8n image has no unpinned default")
    return 0


if __name__ == "__main__":
    sys.exit(main())
