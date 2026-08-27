import os
import sys
import threading
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QAction, QFont
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QSpinBox,
    QSplitter,
    QStatusBar,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from app.agent import AgentConfig, AgentEvent, CodingAgent
from app.llm import LLMConfig, OpenAICompatibleClient
from app.tools import LocalTools


class AgentWorker(QObject):
    event = pyqtSignal(str, str)
    finished = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, task: str, workspace: str, max_steps: int, llm_config: LLMConfig):
        super().__init__()
        self.task = task
        self.workspace = workspace
        self.max_steps = max_steps
        self.llm_config = llm_config
        self.stop_requested = threading.Event()

    def run(self) -> None:
        try:
            client = OpenAICompatibleClient(self.llm_config)
            tools = LocalTools(self.workspace)
            agent = CodingAgent(
                llm=client,
                tools=tools,
                config=AgentConfig(max_steps=self.max_steps),
                on_event=self._on_event,
                should_stop=self.stop_requested.is_set,
            )
            answer = agent.run(self.task)
        except Exception as exc:
            self.failed.emit(str(exc))
            return
        self.finished.emit(answer)

    def _on_event(self, event: AgentEvent) -> None:
        self.event.emit(event.kind, event.message)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.thread: threading.Thread | None = None
        self.worker: AgentWorker | None = None
        self.setWindowTitle("Coding Agent")
        self.resize(1120, 760)
        self._build_ui()
        self._apply_style()

    def _build_ui(self) -> None:
        toolbar = QToolBar("主工具栏")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        choose_action = QAction("选择工作目录", self)
        choose_action.triggered.connect(self.choose_workspace)
        toolbar.addAction(choose_action)

        self.workspace_input = QLineEdit(str(Path.cwd()))
        self.workspace_input.setMinimumWidth(360)
        toolbar.addWidget(QLabel(" 工作目录 "))
        toolbar.addWidget(self.workspace_input)

        self.max_steps = QSpinBox()
        self.max_steps.setRange(1, 100)
        self.max_steps.setValue(30)
        toolbar.addWidget(QLabel(" 最大轮数 "))
        toolbar.addWidget(self.max_steps)

        env_config = LLMConfig.from_env()
        self.base_url_input = QLineEdit(env_config.base_url)
        self.base_url_input.setPlaceholderText("例如：https://api.deepseek.com/v1，也可填完整 /chat/completions 地址")
        self.model_input = QLineEdit(env_config.model)
        self.model_input.setPlaceholderText("例如：deepseek-chat")
        self.api_key_input = QLineEdit(env_config.api_key)
        self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_input.setPlaceholderText("可留空，留空时读取 CODING_AGENT_API_KEY")

        self.task_input = QPlainTextEdit()
        self.task_input.setPlaceholderText("输入要交给 agent 的编程任务，例如：读取项目结构，补充单元测试并运行。")
        self.task_input.setMaximumHeight(150)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log_view.setFont(QFont("Consolas", 10))

        self.result_view = QPlainTextEdit()
        self.result_view.setReadOnly(True)
        self.result_view.setPlaceholderText("最终结果会显示在这里。")

        splitter = QSplitter()
        splitter.addWidget(self.log_view)
        splitter.addWidget(self.result_view)
        splitter.setSizes([760, 360])

        self.start_button = QPushButton("启动 Agent")
        self.start_button.clicked.connect(self.start_agent)
        self.stop_button = QPushButton("停止")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_agent)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        button_row.addWidget(self.start_button)
        button_row.addWidget(self.stop_button)

        config_form = QFormLayout()
        config_form.addRow("Base URL / Endpoint", self.base_url_input)
        config_form.addRow("Model", self.model_input)
        config_form.addRow("API Key", self.api_key_input)

        layout = QVBoxLayout()
        layout.addWidget(QLabel("模型配置"))
        layout.addLayout(config_form)
        layout.addWidget(QLabel("任务"))
        layout.addWidget(self.task_input)
        layout.addLayout(button_row)
        layout.addWidget(QLabel("运行日志 / 最终答复"))
        layout.addWidget(splitter, 1)

        container = QWidget()
        container.setLayout(layout)
        self.setCentralWidget(container)
        self.setStatusBar(QStatusBar())
        self._refresh_status()

    def _apply_style(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow { background: #f6f7f9; }
            QLabel { color: #1f2937; }
            QPlainTextEdit, QLineEdit, QSpinBox {
                background: #ffffff;
                border: 1px solid #cfd6df;
                border-radius: 6px;
                padding: 8px;
                selection-background-color: #2563eb;
            }
            QPushButton {
                background: #1f2937;
                color: #ffffff;
                border: 0;
                border-radius: 6px;
                padding: 8px 16px;
                min-width: 88px;
            }
            QPushButton:disabled { background: #9ca3af; }
            QPushButton:hover:!disabled { background: #111827; }
            QToolBar { background: #ffffff; border-bottom: 1px solid #d7dde5; spacing: 8px; }
            """
        )

    def choose_workspace(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择工作目录", self.workspace_input.text())
        if path:
            self.workspace_input.setText(path)

    def start_agent(self) -> None:
        task = self.task_input.toPlainText().strip()
        workspace = self.workspace_input.text().strip()
        if not task:
            QMessageBox.warning(self, "缺少任务", "请先输入要交给 agent 的任务。")
            return
        if not workspace:
            QMessageBox.warning(self, "缺少工作目录", "请先选择工作目录。")
            return
        llm_config = self._current_llm_config()
        if not llm_config.api_key:
            QMessageBox.warning(self, "缺少 API key", "请先在界面或环境变量 CODING_AGENT_API_KEY 中配置 API key。")
            return
        if not llm_config.base_url:
            QMessageBox.warning(self, "缺少 Base URL", "请先填写 OpenAI 兼容接口地址。")
            return
        if not llm_config.model:
            QMessageBox.warning(self, "缺少模型名", "请先填写模型名，例如 deepseek-chat。")
            return

        self.log_view.clear()
        self.result_view.clear()
        self._append_log("system", f"workspace={workspace}")
        self._append_log("system", f"base_url={llm_config.base_url}")
        self._append_log("system", f"model={llm_config.model}")
        self._append_log("user", task)

        self.worker = AgentWorker(task, workspace, self.max_steps.value(), llm_config)
        self.worker.event.connect(self._append_log)
        self.worker.finished.connect(self._agent_finished)
        self.worker.failed.connect(self._agent_failed)
        self.thread = threading.Thread(target=self.worker.run, name="coding-agent-worker", daemon=True)
        self.thread.start()

        self.start_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self._refresh_status("运行中")

    def stop_agent(self) -> None:
        if self.worker is not None:
            self.worker.stop_requested.set()
            self._append_log("system", "已请求停止，当前模型请求或命令结束后会退出。")
        self.stop_button.setEnabled(False)
        self._refresh_status("停止中")

    def _append_log(self, kind: str, message: str) -> None:
        self.log_view.appendPlainText(f"[{kind}]\n{message}\n")

    def _agent_finished(self, answer: str) -> None:
        self.result_view.setPlainText(answer)
        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.thread = None
        self.worker = None
        self._refresh_status("完成")

    def _agent_failed(self, message: str) -> None:
        self._append_log("error", message)
        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.thread = None
        self.worker = None
        self._refresh_status("失败")

    def _refresh_status(self, state: str = "就绪") -> None:
        config = self._current_llm_config() if hasattr(self, "base_url_input") else LLMConfig.from_env()
        key_state = "已设置 API key" if config.api_key else "未设置 API key"
        self.statusBar().showMessage(f"{state} | model={config.model} | base_url={config.base_url} | {key_state}")

    def _current_llm_config(self) -> LLMConfig:
        env_config = LLMConfig.from_env()
        return LLMConfig(
            api_key=self.api_key_input.text().strip() or env_config.api_key,
            base_url=(self.base_url_input.text().strip() or env_config.base_url).rstrip("/"),
            model=self.model_input.text().strip() or env_config.model,
            temperature=env_config.temperature,
            timeout_seconds=env_config.timeout_seconds,
        )


def main() -> None:
    app = QApplication(sys.argv)

    def show_exception(exc_type, exc_value, traceback):
        QMessageBox.critical(None, "程序异常", f"{exc_type.__name__}: {exc_value}")
        sys.__excepthook__(exc_type, exc_value, traceback)

    sys.excepthook = show_exception
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
