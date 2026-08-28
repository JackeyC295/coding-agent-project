import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass
class LLMConfig:
    api_key: str
    base_url: str
    model: str
    temperature: float = 0.1
    timeout_seconds: int = 120

    @classmethod
    def from_env(cls) -> "LLMConfig":
        return cls(
            api_key=os.environ.get("CODING_AGENT_API_KEY", ""),
            base_url=os.environ.get(
                "CODING_AGENT_BASE_URL",
                "https://api.mooerooster.cloud/v1/chat/completions",
            ).rstrip("/"),
            model=os.environ.get("CODING_AGENT_MODEL", "deepseek-chat"),
        )


class LLMError(RuntimeError):
    pass


class OpenAICompatibleClient:
    def __init__(self, config: LLMConfig):
        self.config = config
        self.last_usage: dict[str, int] = {}

    def chat(self, messages: list[dict[str, Any]]) -> str:
        if not self.config.api_key:
            raise LLMError(
                "未设置 CODING_AGENT_API_KEY。请先在环境变量中配置 API key，再重启应用。"
            )

        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
            "temperature": self.config.temperature,
        }
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url=self._chat_completions_url(),
            data=data,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.config.api_key}",
                "Content-Type": "application/json",
            },
        )

        try:
            with urllib.request.urlopen(request, timeout=self.config.timeout_seconds) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise LLMError(f"模型 API 返回 HTTP {exc.code}: {body}") from exc
        except urllib.error.URLError as exc:
            raise LLMError(f"模型 API 连接失败: {exc.reason}") from exc

        try:
            parsed = json.loads(raw)
            usage = parsed.get("usage") or {}
            self.last_usage = {
                "prompt_tokens": int(usage.get("prompt_tokens", 0) or 0),
                "completion_tokens": int(usage.get("completion_tokens", 0) or 0),
                "total_tokens": int(usage.get("total_tokens", 0) or 0),
            }
            return parsed["choices"][0]["message"]["content"]
        except (KeyError, IndexError, json.JSONDecodeError) as exc:
            raise LLMError(f"模型 API 响应格式无法解析: {raw[:1000]}") from exc

    def _chat_completions_url(self) -> str:
        base_url = self.config.base_url.rstrip("/")
        if base_url.endswith("/chat/completions"):
            return base_url
        return f"{base_url}/chat/completions"
