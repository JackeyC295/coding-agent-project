import base64
from io import BytesIO
import json
import mimetypes
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from app.llm import OpenAICompatibleClient
from app.tools import LocalTools, ToolError


MAX_IMAGE_DATA_URL_BYTES = 512 * 1024
MAX_IMAGE_BINARY_BYTES = int(MAX_IMAGE_DATA_URL_BYTES * 0.72)
MAX_IMAGE_SIDE = 1280
MIN_IMAGE_SIDE = 320
JPEG_QUALITIES = (85, 75, 65, 55, 45)


SYSTEM_PROMPT = """你是一个本地运行的 coding agent。你可以通过工具读写文件、搜索文本、执行命令，完成用户交给你的编程任务。

重要规则：
1. 每轮只能输出一个 JSON 对象，不要输出 Markdown，不要包裹代码块。
2. 需要操作本地环境时，使用 action="tool"。
3. 任务完成时，使用 action="final" 并给出简洁总结。
4. 文件路径必须使用相对工作目录的路径。
5. 写文件前尽量先读取相关文件；执行命令后根据输出继续判断。
6. 不要请求或打印 API key、令牌、密码等凭据。

JSON 格式：
{"thought":"简短说明","action":"tool","tool":"read_file","args":{"path":"main.py"}}
{"thought":"简短说明","action":"final","answer":"最终答复"}
"""


@dataclass
class AgentEvent:
    kind: str
    message: str


@dataclass
class AgentConfig:
    max_steps: int = 30
    max_context_chars: int = 60000


@dataclass
class CodingAgent:
    llm: OpenAICompatibleClient
    tools: LocalTools
    config: AgentConfig = field(default_factory=AgentConfig)
    on_event: Callable[[AgentEvent], None] | None = None
    should_stop: Callable[[], bool] | None = None

    def run(self, task: str, image_paths: list[str] | None = None) -> str:
        messages = self._initial_messages(task, image_paths or [])
        for step in range(1, self.config.max_steps + 1):
            if self.should_stop is not None and self.should_stop():
                final = "任务已由用户停止。"
                self._emit("final", final)
                return final

            self._emit("step", f"第 {step} 轮请求模型")
            messages = self._trim_context(messages)
            raw = self.llm.chat(messages)
            self._emit("model", raw)
            if self.llm.last_usage:
                self._emit("usage", json.dumps(self.llm.last_usage, ensure_ascii=False))

            try:
                decision = parse_model_json(raw)
            except ValueError as exc:
                observation = f"模型输出不是合法 JSON: {exc}"
                messages.append({"role": "assistant", "content": raw})
                messages.append({"role": "user", "content": f"观察结果：{observation}\n请只输出一个合法 JSON 对象。"})
                self._emit("error", observation)
                continue

            action = decision.get("action")
            if action == "final":
                answer = str(decision.get("answer", "")).strip() or "任务完成。"
                self._emit("final", answer)
                return answer

            if action != "tool":
                observation = f"未知 action: {action}"
                messages.append({"role": "assistant", "content": raw})
                messages.append({"role": "user", "content": f"观察结果：{observation}"})
                self._emit("error", observation)
                continue

            tool_name = str(decision.get("tool", ""))
            args = decision.get("args", {})
            self._emit("tool", f"{tool_name}({json.dumps(args, ensure_ascii=False)})")
            try:
                result = self.tools.run(tool_name, args)
            except (ToolError, TypeError, ValueError) as exc:
                result = f"工具执行失败: {exc}"
                self._emit("error", result)
            else:
                self._emit("observation", result)

            messages.append({"role": "assistant", "content": raw})
            messages.append({"role": "user", "content": f"观察结果：\n{result}"})

        final = f"达到最大循环次数 {self.config.max_steps}，任务尚未明确结束。请检查日志后继续。"
        self._emit("final", final)
        return final

    def _initial_messages(self, task: str, image_paths: list[str]) -> list[dict]:
        tool_docs = "\n".join(
            f"- {spec.name}: {spec.description}; 参数: {json.dumps(spec.args_schema, ensure_ascii=False)}"
            for spec in self.tools.specs
        )
        user_content = self._user_content(task, image_paths)
        return [
            {"role": "system", "content": SYSTEM_PROMPT + "\n可用工具：\n" + tool_docs},
            {"role": "user", "content": user_content},
        ]

    def _trim_context(self, messages: list[dict]) -> list[dict]:
        total = sum(message_content_length(message.get("content", "")) for message in messages)
        if total <= self.config.max_context_chars:
            return messages

        system = messages[0]
        tail = messages[-12:]
        summary = {
            "role": "user",
            "content": "上下文过长，已保留最近步骤。继续根据最近观察推进任务；必要时重新读取文件。",
        }
        first_user = messages[1] if len(messages) > 1 and has_image_content(messages[1].get("content")) else None
        if first_user is not None and first_user not in tail:
            return [system, first_user, summary, *tail]
        return [system, summary, *tail]

    def _user_content(self, task: str, image_paths: list[str]):
        if not image_paths:
            return task

        content = [
            {
                "type": "text",
                "text": (
                    task
                    + "\n\n用户附加了图片。若当前模型支持视觉能力，请直接观察图片内容后回答；"
                    "不要只根据本地文件名判断，也不要优先尝试 OCR 工具。"
                ),
            }
        ]
        for image_path in image_paths:
            data_url = image_data_url(image_path)
            if data_url:
                content.append({"type": "image_url", "image_url": {"url": data_url}})
        return content if len(content) > 1 else task

    def _emit(self, kind: str, message: str) -> None:
        if self.on_event is not None:
            self.on_event(AgentEvent(kind, message))


def parse_model_json(text: str) -> dict:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            raise ValueError("未找到 JSON 对象")
        parsed = json.loads(match.group(0))

    if not isinstance(parsed, dict):
        raise ValueError("顶层 JSON 必须是对象")
    return parsed


def image_data_url(path: str) -> str | None:
    target = Path(path)
    if not target.exists() or not target.is_file():
        return None
    image_bytes, mime_type = compressed_image_bytes(target)
    if image_bytes is None:
        return None
    encoded = base64.b64encode(image_bytes).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def compressed_image_bytes(path: Path) -> tuple[bytes | None, str]:
    try:
        original = path.read_bytes()
    except OSError:
        return None, "image/jpeg"

    mime_type = mimetypes.guess_type(str(path))[0] or "image/png"
    if len(original) <= MAX_IMAGE_BINARY_BYTES and mime_type in {"image/jpeg", "image/png", "image/webp"}:
        return original, mime_type

    try:
        from PIL import Image
    except ImportError:
        return original, mime_type

    try:
        with Image.open(path) as image:
            image = image.convert("RGB")
            width, height = image.size
            side = min(max(width, height), MAX_IMAGE_SIDE)
            while side >= MIN_IMAGE_SIDE:
                candidate = image.copy()
                scale = side / max(width, height)
                if scale < 1:
                    candidate = candidate.resize((max(1, int(width * scale)), max(1, int(height * scale))))
                for quality in JPEG_QUALITIES:
                    output = BytesIO()
                    candidate.save(output, format="JPEG", quality=quality, optimize=True)
                    data = output.getvalue()
                    if len(data) <= MAX_IMAGE_BINARY_BYTES:
                        return data, "image/jpeg"
                side = int(side * 0.75)

            output = BytesIO()
            image.thumbnail((MIN_IMAGE_SIDE, MIN_IMAGE_SIDE))
            image.save(output, format="JPEG", quality=40, optimize=True)
            return output.getvalue(), "image/jpeg"
    except OSError:
        return original, mime_type


def message_content_length(content) -> int:
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        total = 0
        for item in content:
            if isinstance(item, dict):
                if item.get("type") == "text":
                    total += len(str(item.get("text", "")))
                elif item.get("type") == "image_url":
                    total += 1024
            else:
                total += len(str(item))
        return total
    return len(str(content))


def has_image_content(content) -> bool:
    if not isinstance(content, list):
        return False
    return any(isinstance(item, dict) and item.get("type") == "image_url" for item in content)
