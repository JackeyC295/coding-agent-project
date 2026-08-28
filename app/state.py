import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


APP_DIR_NAME = "CodingAgentProject"
BEIJING_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")


def beijing_tz():
    try:
        return ZoneInfo("Asia/Shanghai")
    except ZoneInfoNotFoundError:
        return BEIJING_TZ


def beijing_now_iso() -> str:
    return datetime.now(beijing_tz()).isoformat(timespec="seconds")


def beijing_time_label(value: str | None = None) -> str:
    if value:
        try:
            dt = datetime.fromisoformat(value)
        except ValueError:
            dt = datetime.now(beijing_tz())
    else:
        dt = datetime.now(beijing_tz())
    return dt.astimezone(beijing_tz()).strftime("%Y-%m-%d %H:%M:%S")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def app_state_path() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if base:
        root = Path(base) / APP_DIR_NAME
    else:
        root = Path.home() / f".{APP_DIR_NAME}"
    root.mkdir(parents=True, exist_ok=True)
    return root / "state.json"


def attachments_dir() -> Path:
    root = app_state_path().parent / "attachments"
    root.mkdir(parents=True, exist_ok=True)
    return root


@dataclass
class ModelProfile:
    id: str
    name: str
    base_url: str
    env_var: str = "CODING_AGENT_API_KEY"


@dataclass
class MessageRecord:
    role: str
    content: str
    created_at: str = field(default_factory=beijing_now_iso)
    attachments: list[str] = field(default_factory=list)
    logs: list[dict[str, str]] = field(default_factory=list)
    code_changes: list[dict[str, int | str]] = field(default_factory=list)
    model_name: str = ""
    token_usage: dict[str, int] = field(default_factory=dict)
    elapsed_seconds: float | None = None


@dataclass
class ConversationRecord:
    id: str
    title: str
    created_at: str = field(default_factory=beijing_now_iso)
    messages: list[MessageRecord] = field(default_factory=list)


@dataclass
class ProjectRecord:
    id: str
    name: str
    workspace: str
    created_at: str = field(default_factory=beijing_now_iso)
    conversations: list[ConversationRecord] = field(default_factory=list)


@dataclass
class AppState:
    active_project_id: str | None = None
    active_conversation_id: str | None = None
    models: list[ModelProfile] = field(default_factory=list)
    selected_model_id: str = "deepseek-chat-default"
    projects: list[ProjectRecord] = field(default_factory=list)


class StateStore:
    def __init__(self, path: Path | None = None):
        self.path = path or app_state_path()

    def load(self) -> AppState:
        if not self.path.exists():
            return self._default_state()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return self._default_state()
        return self._state_from_dict(raw)

    def save(self, state: AppState) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = asdict(state)
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _default_state(self) -> AppState:
        return AppState(models=[default_model_profile()])

    def _state_from_dict(self, raw: dict[str, Any]) -> AppState:
        models = [
            ModelProfile(
                id=str(item.get("id", new_id("model"))),
                name=str(item.get("name", "deepseek-chat")),
                base_url=str(item.get("base_url", "https://api.mooerooster.cloud/v1/chat/completions")),
                env_var=str(item.get("env_var", "CODING_AGENT_API_KEY")),
            )
            for item in raw.get("models", [])
        ]
        if not models:
            models = [default_model_profile()]

        projects: list[ProjectRecord] = []
        for project in raw.get("projects", []):
            conversations: list[ConversationRecord] = []
            for conversation in project.get("conversations", []):
                messages = [
                    MessageRecord(
                        role=str(message.get("role", "")),
                        content=str(message.get("content", "")),
                        created_at=str(message.get("created_at", beijing_now_iso())),
                        attachments=list(message.get("attachments", [])),
                        logs=list(message.get("logs", [])),
                        code_changes=list(message.get("code_changes", [])),
                        model_name=str(message.get("model_name", "")),
                        token_usage=dict(message.get("token_usage", {})),
                        elapsed_seconds=message.get("elapsed_seconds"),
                    )
                    for message in conversation.get("messages", [])
                ]
                conversations.append(
                    ConversationRecord(
                        id=str(conversation.get("id", new_id("chat"))),
                        title=str(conversation.get("title", "新对话")),
                        created_at=str(conversation.get("created_at", beijing_now_iso())),
                        messages=messages,
                    )
                )
            projects.append(
                ProjectRecord(
                    id=str(project.get("id", new_id("project"))),
                    name=str(project.get("name", "未命名项目")),
                    workspace=str(project.get("workspace", "")),
                    created_at=str(project.get("created_at", beijing_now_iso())),
                    conversations=conversations,
                )
            )

        return AppState(
            active_project_id=raw.get("active_project_id"),
            active_conversation_id=raw.get("active_conversation_id"),
            models=models,
            selected_model_id=str(raw.get("selected_model_id", models[0].id)),
            projects=projects,
        )


def default_model_profile() -> ModelProfile:
    return ModelProfile(
        id="deepseek-chat-default",
        name="deepseek-chat",
        base_url="https://api.mooerooster.cloud/v1/chat/completions",
        env_var="CODING_AGENT_API_KEY",
    )
