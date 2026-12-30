"""Read server settings on demand. Never store credentials in graph state."""

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Provider:
    key: str = field(repr=False)
    url: str
    model: str
    deepseek: bool
    status: str


def provider():
    import streamlit as st
    from streamlit.errors import StreamlitSecretNotFoundError

    try:
        secrets = st.secrets.to_dict()
    except (StreamlitSecretNotFoundError, FileNotFoundError):
        secrets = {}
    except Exception:
        return Provider("", "", "", False, "Secrets 读取失败，请检查 TOML 格式。")

    def get(source, *names):
        for name in names:
            value = source.get(name)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return ""

    for src in (secrets, os.environ):
        for section in ("deepseek", "DeepSeek", "DEEPSEEK", "openai", "llm", ""):
            block = src.get(section, {}) if section else src
            if not hasattr(block, "get"):
                continue
            ds = get(block, "DEEPSEEK_API_KEY", "DEEPSEEK_KEY")
            key = (
                ds
                or get(block, "OPENAI_API_KEY")
                or (get(block, "api_key", "API_KEY") if section else "")
            )
            if not key:
                continue
            url = get(
                block,
                "DEEPSEEK_BASE_URL",
                "OPENAI_BASE_URL",
                "OPENAI_API_BASE",
                "base_url",
                "BASE_URL",
            )
            model = get(block, "DEEPSEEK_MODEL", "OPENAI_MODEL", "model", "MODEL")
            deep = bool(
                ds
                or section.lower() == "deepseek"
                or "api.deepseek.com" in url
                or model.lower().startswith("deepseek")
            )
            if deep:
                url = url or "https://api.deepseek.com"
                if not model or (
                    model.lower() == "deepseek-chat"
                    and url.rstrip("/")
                    in (
                        "https://api.deepseek.com",
                        "https://api.deepseek.com/v1",
                        "https://api.deepseek.com/chat/completions",
                    )
                ):
                    model = "deepseek-flash"
            else:
                url = url or "https://api.openai.com/v1"
                model = model or "gpt-4o-mini"
            return Provider(key, url, model, deep, "已读取配置 · 尚未验证连接")
    return Provider(
        "",
        "",
        "",
        False,
        "未读取到密钥。请在应用 Settings → Secrets 保存根级 DEEPSEEK_API_KEY。",
    )
