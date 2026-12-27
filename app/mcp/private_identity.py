"""个人资料只暴露给单独授权的本机 stdio 客户端，不接入普通检索、简报、Web 或 HTTP。"""
from __future__ import annotations

from typing import Literal

from app.security.private_identity import CLIENTS, PrivateIdentity

Field = Literal["name", "class_name", "student_id", "github_login", "github_noreply"]


def attach_reader(server, runtime, *, client: str, grant: str, transport: str,
                  profile: str, permission: str) -> bool:
    if not (transport == "stdio" and profile in {"core", "readonly"} and permission == "read"
            and client in CLIENTS and grant and len(grant) <= 4096):
        return False
    store = PrivateIdentity(runtime.config.data_dir)

    @server.tool(
        name="pmos_private_identity",
        description=(
            "本人许可的个人资料按需只读。仅在用户的当前任务确实需要本人资料时请求最少字段。"
            "禁止在新任务启动、常规检索或自动摘要中调用，不得保存到共享记忆、日志或未经授权的外发内容。"
            "name 姓名，class_name 班级，student_id 学号，github_login GitHub 用户名，"
            "github_noreply 匿名提交邮箱。不能用作 GitHub 的在线身份核验凭据。"
        ),
    )
    def pmos_private_identity(fields: list[Field]) -> dict[str, str]:
        try:
            return store.for_client(client, grant, fields)
        except Exception:
            raise ValueError("无法读取所选个人资料，请检查本机授权及字段。") from None

    return True
