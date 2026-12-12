#!/usr/bin/env python3
"""从 Google Secret Manager 读取密钥，输出 shell 的 export 语句。

由 start.sh 在启动后端前调用：密钥只进入后端进程的环境变量，不写到磁盘上。
通过虚拟机元数据服务拿到服务账号的访问令牌，只用标准库，不需要额外依赖。
"""
import base64
import json
import shlex
import sys
import urllib.request

METADATA = "http://metadata.google.internal/computeMetadata/v1/"
# 环境变量名 → Secret Manager 里的密钥名
SECRETS = {
    "EVOLVE_TOKEN": "evolve-token",
}


def metadata(path: str) -> str:
    req = urllib.request.Request(METADATA + path, headers={"Metadata-Flavor": "Google"})
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.read().decode()


def main() -> None:
    project = metadata("project/project-id")
    token = json.loads(metadata("instance/service-accounts/default/token"))["access_token"]
    for env, name in SECRETS.items():
        url = f"https://secretmanager.googleapis.com/v1/projects/{project}/secrets/{name}/versions/latest:access"
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())["payload"]["data"]
        value = base64.b64decode(data).decode().strip()
        if not value:
            raise ValueError("Required secret is empty")
        print(f"export {env}={shlex.quote(value)}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # 只打印错误类型，不泄露任何内容
        print(f"读取 Secret Manager 失败：{type(e).__name__}", file=sys.stderr)
        sys.exit(1)
