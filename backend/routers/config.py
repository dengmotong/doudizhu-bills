"""配置接口：向页面暴露「服务端生效的 AI 配置」，用于展示与核对。

安全约定：
- 永远不返回明文 API Key，只返回是否已配置 + 掩码提示（形如 sk-cq1……qlap）。
- 页面上用户填写的配置只作为「浏览器覆盖」，是否生效由用户在页面点击保存决定；
  未覆盖时后端一律使用环境变量 / .env 的值。
"""
import os

from fastapi import APIRouter

from ..config import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    OPENAI_API_KEY,
    OPENAI_BASE_URL,
    OPENAI_MODEL,
)

router = APIRouter(prefix="/api", tags=["config"])


def mask_secret(value: str) -> str:
    """把密钥打码成可用于核对的提示，绝不泄露完整值。

    sk-cq1vxhiyl1c64jkiicalhkt0ow4dluav2x48e1g9e3e8qlap -> sk-cq1……qlap
    """
    if not value:
        return ""
    if len(value) <= 8:
        return "•" * len(value)
    return f"{value[:5]}……{value[-4:]}"


def resolve_source(env_value: str | None, current: str, default: str) -> str:
    """判断某个配置项的来源：环境变量 / .env = server，否则用内置默认值。"""
    if env_value:
        return "server"
    return "default" if current == default else "server"


@router.get("/config")
def get_config():
    """返回服务端生效的 AI 配置（Key 打码）。

    前端据此展示「当前生效值」，并判断哪些字段已由服务端配置，
    从而避免用页面的默认值把后端配置覆盖掉。
    """
    key_from_env = bool(OPENAI_API_KEY)
    return {
        "api_key": {
            "set": key_from_env,
            "source": "server" if key_from_env else "unset",
            "hint": mask_secret(OPENAI_API_KEY),
        },
        "base_url": {
            "value": OPENAI_BASE_URL,
            "source": resolve_source(os.environ.get("OPENAI_BASE_URL"), OPENAI_BASE_URL, DEFAULT_BASE_URL),
            "default": DEFAULT_BASE_URL,
        },
        "model": {
            "value": OPENAI_MODEL,
            "source": resolve_source(os.environ.get("OPENAI_MODEL"), OPENAI_MODEL, DEFAULT_MODEL),
            "default": DEFAULT_MODEL,
        },
    }
