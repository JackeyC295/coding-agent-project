import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


class ToolError(RuntimeError):
    pass


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_schema: dict[str, str]


class LocalTools:
    def __init__(self, workspace: str):
        self.workspace = Path(workspace).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self._tools: dict[str, Callable[..., str]] = {
            "list_dir": self.list_dir,
            "read_file": self.read_file,
            "write_file": self.write_file,
            "append_file": self.append_file,
            "search_text": self.search_text,
            "run_command": self.run_command,
        }

    @property
    def specs(self) -> list[ToolSpec]:
        return [
            ToolSpec("list_dir", "列出工作目录内的文件和子目录", {"path": "相对路径，可省略"}),
            ToolSpec("read_file", "读取 UTF-8 文本文件", {"path": "相对路径"}),
            ToolSpec("write_file", "写入 UTF-8 文本文件，会自动创建父目录", {"path": "相对路径", "content": "完整文件内容"}),
            ToolSpec("append_file", "向 UTF-8 文本文件末尾追加内容", {"path": "相对路径", "content": "追加内容"}),
            ToolSpec("search_text", "在工作目录内搜索文本，返回匹配行", {"query": "搜索文本", "path": "相对路径，可省略"}),
            ToolSpec("run_command", "在工作目录中执行命令并返回输出", {"command": "命令字符串", "timeout": "超时秒数，可省略"}),
        ]

    def run(self, name: str, args: dict[str, Any]) -> str:
        tool = self._tools.get(name)
        if tool is None:
            raise ToolError(f"未知工具: {name}")
        if not isinstance(args, dict):
            raise ToolError("工具参数必须是 JSON 对象")
        return tool(**args)

    def _resolve(self, path: str | None = None) -> Path:
        if path in (None, ""):
            candidate = self.workspace
        else:
            candidate = (self.workspace / path).resolve()
        try:
            candidate.relative_to(self.workspace)
        except ValueError as exc:
            raise ToolError(f"路径越界，拒绝访问: {path}") from exc
        return candidate

    def list_dir(self, path: str | None = None) -> str:
        target = self._resolve(path)
        if not target.exists():
            raise ToolError(f"目录不存在: {path}")
        if not target.is_dir():
            raise ToolError(f"不是目录: {path}")

        rows = []
        for item in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            kind = "dir " if item.is_dir() else "file"
            rel = item.relative_to(self.workspace)
            size = "" if item.is_dir() else f" {item.stat().st_size} bytes"
            rows.append(f"{kind} {rel}{size}")
        return "\n".join(rows) if rows else "(空目录)"

    def read_file(self, path: str) -> str:
        target = self._resolve(path)
        if not target.exists():
            raise ToolError(f"文件不存在: {path}")
        if not target.is_file():
            raise ToolError(f"不是文件: {path}")
        return target.read_text(encoding="utf-8", errors="replace")

    def write_file(self, path: str, content: str) -> str:
        target = self._resolve(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"已写入 {target.relative_to(self.workspace)} ({len(content)} chars)"

    def append_file(self, path: str, content: str) -> str:
        target = self._resolve(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as file:
            file.write(content)
        return f"已追加 {target.relative_to(self.workspace)} ({len(content)} chars)"

    def search_text(self, query: str, path: str | None = None) -> str:
        root = self._resolve(path)
        if not root.exists():
            raise ToolError(f"搜索路径不存在: {path}")

        files = [root] if root.is_file() else [
            p for p in root.rglob("*")
            if p.is_file() and ".git" not in p.parts and p.stat().st_size <= 1024 * 1024
        ]
        matches: list[str] = []
        for file_path in files:
            try:
                lines = file_path.read_text(encoding="utf-8", errors="ignore").splitlines()
            except OSError:
                continue
            for index, line in enumerate(lines, start=1):
                if query in line:
                    rel = file_path.relative_to(self.workspace)
                    matches.append(f"{rel}:{index}: {line[:240]}")
                    if len(matches) >= 200:
                        return "\n".join(matches)
        return "\n".join(matches) if matches else "(没有匹配)"

    def run_command(self, command: str, timeout: int | None = None) -> str:
        if not command.strip():
            raise ToolError("命令不能为空")
        timeout_seconds = int(timeout or 60)
        env = os.environ.copy()
        env.pop("CODING_AGENT_API_KEY", None)
        try:
            completed = subprocess.run(
                command,
                cwd=str(self.workspace),
                shell=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_seconds,
                env=env,
            )
        except subprocess.TimeoutExpired as exc:
            raise ToolError(f"命令超时 ({timeout_seconds}s): {exc}") from exc

        stdout = completed.stdout.strip()
        stderr = completed.stderr.strip()
        parts = [f"exit_code={completed.returncode}"]
        if stdout:
            parts.append(f"stdout:\n{stdout[:12000]}")
        if stderr:
            parts.append(f"stderr:\n{stderr[:12000]}")
        return "\n\n".join(parts)

