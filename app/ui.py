import json
import os
import re
import sys
import threading
import time
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QObject, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QImage,
    QPageSize,
    QPagedPaintDevice,
    QPainter,
    QPdfWriter,
    QPalette,
    QPixmap,
    QTextCharFormat,
    QTextCursor,
)
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStatusBar,
    QTextBrowser,
    QTextEdit,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.agent import AgentConfig, AgentEvent, CodingAgent
from app.llm import LLMConfig, OpenAICompatibleClient
from app.state import (
    AppState,
    ConversationRecord,
    MessageRecord,
    ModelProfile,
    ProjectRecord,
    StateStore,
    attachments_dir,
    beijing_now_iso,
    beijing_time_label,
    new_id,
)
from app.tools import LocalTools


def resource_path(relative_path: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / relative_path


def short_title(text: str, limit: int = 12) -> str:
    collapsed = " ".join(text.strip().split())
    if not collapsed:
        return "新对话"
    return collapsed[:limit] + ("..." if len(collapsed) > limit else "")


def conversation_title(conversation: ConversationRecord) -> str:
    for message in conversation.messages:
        if message.role == "user" and message.content.strip():
            return short_title(message.content)
    return short_title(conversation.title)


CONTEXT_CHAR_LIMIT = AgentConfig().max_context_chars


def apply_dark_palette(app: QApplication) -> None:
    app.setStyle("Fusion")
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#11141a"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#eef2f8"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#181b22"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#202631"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#232832"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#f8fafc"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#eef2f8"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#252b35"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#f8fafc"))
    palette.setColor(QPalette.ColorRole.BrightText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#8b93a3"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#3b82f6"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    app.setPalette(palette)


def first_matching_snippet(conversation: ConversationRecord, needle: str, limit: int = 46) -> str:
    for message in conversation.messages:
        content = " ".join(message.content.split())
        index = content.lower().find(needle)
        if index == -1:
            continue
        start = max(0, index - 8)
        snippet = content[start:start + limit]
        prefix = "..." if start > 0 else ""
        suffix = "..." if start + limit < len(content) else ""
        return f"{prefix}{snippet}{suffix}"
    return ""


def first_matching_message(conversation: ConversationRecord, needle: str) -> tuple[int, str] | None:
    for index, message in enumerate(conversation.messages):
        content = " ".join(message.content.split())
        if needle in content.lower():
            return index, first_matching_snippet(conversation, needle)
    return None


class AgentWorker(QObject):
    event = pyqtSignal(str, str)
    finished = pyqtSignal(str, float)
    failed = pyqtSignal(str, float)

    def __init__(
        self,
        task: str,
        workspace: str,
        max_steps: int,
        llm_config: LLMConfig,
        image_paths: list[str] | None = None,
    ):
        super().__init__()
        self.task = task
        self.workspace = workspace
        self.max_steps = max_steps
        self.llm_config = llm_config
        self.image_paths = image_paths or []
        self.stop_requested = threading.Event()

    def run(self) -> None:
        started = time.monotonic()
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
            answer = agent.run(self.task, image_paths=self.image_paths)
        except Exception as exc:
            self.failed.emit(str(exc), time.monotonic() - started)
            return
        self.finished.emit(answer, time.monotonic() - started)

    def _on_event(self, event: AgentEvent) -> None:
        self.event.emit(event.kind, event.message)


class AddModelDialog(QDialog):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("添加模型")
        self.resize(520, 220)

        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("例如 deepseek-chat")
        self.base_url_input = QLineEdit()
        self.base_url_input.setPlaceholderText("OpenAI 兼容 Base URL 或 /chat/completions Endpoint")
        self.env_input = QLineEdit("CODING_AGENT_API_KEY")
        self.session_key_input = QLineEdit()
        self.session_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.session_key_input.setPlaceholderText("可选，仅本次运行使用，不会保存")

        form = QFormLayout()
        form.addRow("模型名称", self.name_input)
        form.addRow("Base URL", self.base_url_input)
        form.addRow("环境变量名", self.env_input)
        form.addRow("临时 API Key", self.session_key_input)

        ok_button = QPushButton("添加")
        cancel_button = QPushButton("取消")
        ok_button.clicked.connect(self.accept)
        cancel_button.clicked.connect(self.reject)

        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(ok_button)
        row.addWidget(cancel_button)

        layout = QVBoxLayout()
        layout.addLayout(form)
        layout.addWidget(QLabel("真实 API Key 不会写入配置文件；推荐使用环境变量。"))
        layout.addLayout(row)
        self.setLayout(layout)

    def values(self) -> tuple[str, str, str, str]:
        return (
            self.name_input.text().strip(),
            self.base_url_input.text().strip(),
            self.env_input.text().strip() or "CODING_AGENT_API_KEY",
            self.session_key_input.text().strip(),
        )


class SearchDialog(QDialog):
    conversation_selected = pyqtSignal(str, str, int, str)

    def __init__(self, state: AppState, parent: QWidget | None = None):
        super().__init__(parent)
        self.state = state
        self.setWindowTitle("搜索")
        self.resize(780, 420)
        self.setObjectName("SearchDialog")

        self.query_input = QLineEdit()
        self.query_input.setPlaceholderText("搜索聊天、项目或工作目录")
        self.query_input.textChanged.connect(self.refresh_results)

        label = QLabel("聊天")
        label.setObjectName("Muted")

        self.results = QListWidget()
        self.results.itemDoubleClicked.connect(self._select_item)
        self.results.itemClicked.connect(self._select_item)

        layout = QVBoxLayout()
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        layout.addWidget(self.query_input)
        layout.addWidget(label)
        layout.addWidget(self.results, 1)
        self.setLayout(layout)
        self.refresh_results("")

    def refresh_results(self, query: str) -> None:
        self.results.clear()
        needle = query.strip().lower()
        if not needle:
            return
        for project in self.state.projects:
            for conversation in project.conversations:
                title = conversation_title(conversation)
                haystack = "\n".join(
                    [project.name, project.workspace, title]
                    + [message.content for message in conversation.messages]
                ).lower()
                if needle not in haystack:
                    continue
                message_match = first_matching_message(conversation, needle)
                message_index = message_match[0] if message_match else -1
                snippet = (message_match[1] if message_match else "") or project.workspace
                item = QListWidgetItem(f"{title}\n{snippet}")
                item.setData(Qt.ItemDataRole.UserRole, (project.id, conversation.id, message_index, query.strip()))
                self.results.addItem(item)

    def _select_item(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data:
            return
        self.conversation_selected.emit(data[0], data[1], int(data[2]), str(data[3]))
        self.accept()


class AttachmentInput(QPlainTextEdit):
    attachments_added = pyqtSignal(object)
    image_pasted = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)

    def canInsertFromMimeData(self, source) -> bool:
        return source.hasUrls() or source.hasImage() or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source) -> None:
        if source.hasUrls():
            paths = [Path(url.toLocalFile()) for url in source.urls() if url.isLocalFile()]
            if paths:
                self.attachments_added.emit(paths)
                return
        if source.hasImage():
            self.image_pasted.emit(source.imageData())
            return
        super().insertFromMimeData(source)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls() or event.mimeData().hasImage():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasUrls() or event.mimeData().hasImage():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        mime = event.mimeData()
        if mime.hasUrls():
            paths = [Path(url.toLocalFile()) for url in mime.urls() if url.isLocalFile()]
            if paths:
                self.attachments_added.emit(paths)
                event.acceptProposedAction()
                return
        if mime.hasImage():
            self.image_pasted.emit(mime.imageData())
            event.acceptProposedAction()
            return
        super().dropEvent(event)


class MarkdownView(QTextBrowser):
    def __init__(self, markdown: str, render_markdown: bool = True):
        super().__init__()
        self.setObjectName("MarkdownView")
        self.setReadOnly(True)
        self.setOpenExternalLinks(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.document().setDocumentMargin(0)
        if render_markdown:
            self.setMarkdown(markdown)
        else:
            self.setPlainText(markdown)
        self.document().contentsChanged.connect(self._fit_to_document)
        self._fit_to_document()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_to_document()

    def _fit_to_document(self) -> None:
        self.document().setTextWidth(max(1, self.viewport().width()))
        height = int(self.document().size().height()) + 4
        self.setMinimumHeight(height)
        self.setMaximumHeight(height)


class CodeBlockWidget(QFrame):
    def __init__(self, code: str, language: str = ""):
        super().__init__()
        self.code = code
        self.setObjectName("CodeBlock")

        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.setLayout(layout)

        header = QWidget()
        header.setObjectName("CodeBlockHeader")
        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(12, 6, 10, 6)
        header.setLayout(header_layout)

        title = QLabel((language or "text").upper())
        title.setObjectName("CodeBlockLanguage")
        copy_button = QToolButton()
        copy_button.setObjectName("CodeCopyButton")
        copy_button.setText("复制")
        copy_button.setToolTip("复制代码块内容")
        copy_button.clicked.connect(self.copy_code)

        header_layout.addWidget(title)
        header_layout.addStretch(1)
        header_layout.addWidget(copy_button)

        self.editor = QPlainTextEdit()
        self.editor.setObjectName("CodeBlockEditor")
        self.editor.setReadOnly(True)
        self.editor.setPlainText(code)
        self.editor.setFont(QFont("Consolas", 10))
        self.editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.editor.setMinimumHeight(self._preferred_height())
        self.editor.setMaximumHeight(self._preferred_height())

        layout.addWidget(header)
        layout.addWidget(self.editor)

    def copy_code(self) -> None:
        QApplication.clipboard().setText(self.code)

    def _preferred_height(self) -> int:
        line_count = max(1, self.code.count("\n") + 1)
        return min(420, max(96, line_count * 22 + 24))


class TitleBar(QWidget):
    def __init__(self, window: QMainWindow):
        super().__init__(window)
        self.window = window
        self.drag_start = None
        self.setObjectName("TitleBar")
        self.setFixedHeight(44)

        icon = QLabel()
        icon.setFixedSize(24, 24)
        pixmap = QPixmap(str(resource_path("assets/app_icon.png")))
        if not pixmap.isNull():
            icon.setPixmap(
                pixmap.scaled(
                    24,
                    24,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )

        title = QLabel("Lets coding")
        title.setObjectName("WindowTitle")

        self.search_button = QToolButton()
        self.search_button.setObjectName("TitleButton")
        self.search_button.setText("⌕")
        self.search_button.setToolTip("搜索")
        self.search_button.clicked.connect(window.open_search_dialog)

        self.sidebar_button = QToolButton()
        self.sidebar_button.setObjectName("TitleButton")
        self.sidebar_button.setText("☰")
        self.sidebar_button.setToolTip("收起侧边栏")
        self.sidebar_button.clicked.connect(window.toggle_sidebar)

        self.minimize_button = QToolButton()
        self.minimize_button.setObjectName("TitleButton")
        self.minimize_button.setText("−")
        self.minimize_button.setToolTip("最小化")
        self.minimize_button.clicked.connect(window.showMinimized)

        self.maximize_button = QToolButton()
        self.maximize_button.setObjectName("TitleButton")
        self.maximize_button.setText("□")
        self.maximize_button.setToolTip("最大化/还原")
        self.maximize_button.clicked.connect(self.toggle_maximize)

        self.close_button = QToolButton()
        self.close_button.setObjectName("CloseButton")
        self.close_button.setText("×")
        self.close_button.setToolTip("关闭")
        self.close_button.clicked.connect(window.close)

        layout = QHBoxLayout()
        layout.setContentsMargins(12, 0, 8, 0)
        layout.setSpacing(10)
        layout.addWidget(self.search_button)
        layout.addWidget(self.sidebar_button)
        layout.addWidget(icon)
        layout.addWidget(title)
        layout.addStretch(1)
        layout.addWidget(self.minimize_button)
        layout.addWidget(self.maximize_button)
        layout.addWidget(self.close_button)
        self.setLayout(layout)

    def toggle_maximize(self) -> None:
        if self.window.isMaximized():
            self.window.showNormal()
            self.maximize_button.setText("□")
        else:
            self.window.showMaximized()
            self.maximize_button.setText("❐")

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_start = event.globalPosition().toPoint() - self.window.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self.drag_start is not None and event.buttons() & Qt.MouseButton.LeftButton:
            if self.window.isMaximized():
                return
            self.window.move(event.globalPosition().toPoint() - self.drag_start)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self.drag_start = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_maximize()
            event.accept()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.store = StateStore()
        self.state: AppState = self.store.load()
        self.thread: threading.Thread | None = None
        self.worker: AgentWorker | None = None
        self.session_api_keys: dict[str, str] = {}
        self.pending_attachments: list[Path] = []
        self.active_assistant_message: MessageRecord | None = None
        self.active_code_changes: dict[str, dict[str, int | str]] = {}
        self.active_token_usage: dict[str, int] = {}
        self.active_log_box: QPlainTextEdit | None = None
        self.active_log_toggle: QToolButton | None = None
        self.message_frames: list[QFrame] = []

        self.setWindowTitle("Lets coding")
        self.setWindowIcon(QIcon(str(resource_path("assets/app_icon.png"))))
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.resize(1280, 820)
        self._build_ui()
        self._apply_style()
        self._refresh_model_selector()
        self._refresh_project_list()
        self._load_active_conversation()

    def _build_ui(self) -> None:
        self.max_steps = QSpinBox()
        self.max_steps.setRange(1, 100)
        self.max_steps.setValue(30)

        self.sidebar_panel = QWidget()
        self.sidebar_panel.setObjectName("SidebarPanel")
        self.sidebar_panel.setFixedWidth(300)
        self.sidebar = QListWidget()
        self.sidebar.itemClicked.connect(self._sidebar_item_clicked)

        new_project_button = QPushButton("新建项目")
        new_project_button.clicked.connect(self.create_project)
        new_chat_button = QPushButton("新建对话")
        new_chat_button.clicked.connect(self.create_conversation)
        delete_chat_button = QPushButton("删除对话")
        delete_chat_button.clicked.connect(self.delete_conversation)

        sidebar_actions = QHBoxLayout()
        sidebar_actions.setSpacing(6)
        sidebar_actions.addWidget(new_project_button)
        sidebar_actions.addWidget(new_chat_button)

        max_steps_row = QHBoxLayout()
        max_steps_row.addWidget(QLabel("最大轮数"))
        max_steps_row.addWidget(self.max_steps)

        sidebar_layout = QVBoxLayout()
        sidebar_layout.setContentsMargins(10, 10, 10, 10)
        sidebar_layout.setSpacing(8)
        sidebar_layout.addLayout(sidebar_actions)
        sidebar_layout.addWidget(delete_chat_button)
        sidebar_layout.addLayout(max_steps_row)
        sidebar_layout.addWidget(self.sidebar, 1)
        self.sidebar_panel.setLayout(sidebar_layout)

        self.empty_label = QLabel("从左侧新建或选择项目")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.project_title = QLabel()
        self.project_title.setObjectName("ProjectTitle")
        self.open_workspace_button = QToolButton()
        self.open_workspace_button.setObjectName("FolderButton")
        self.open_workspace_button.setToolTip("打开工作目录")
        self.open_workspace_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon))
        self.open_workspace_button.clicked.connect(self.open_workspace)
        self.workspace_label = QLabel()
        self.workspace_label.setObjectName("Muted")

        self.model_selector = QComboBox()
        self.model_selector.currentIndexChanged.connect(self._model_changed)
        self.add_model_button = QToolButton()
        self.add_model_button.setText("+")
        self.add_model_button.setToolTip("添加模型")
        self.add_model_button.clicked.connect(self.add_model)
        self.delete_model_button = QToolButton()
        self.delete_model_button.setText("×")
        self.delete_model_button.setToolTip("删除当前模型")
        self.delete_model_button.clicked.connect(self.delete_model)
        self.usage_label = QLabel()
        self.usage_label.setObjectName("UsageLabel")
        self.export_pdf_button = QPushButton("导出 PDF")
        self.export_pdf_button.clicked.connect(self.export_conversation_pdf)

        header_row = QHBoxLayout()
        header_row.addWidget(self.open_workspace_button)
        header_row.addWidget(self.project_title, 1)
        header_row.addWidget(self.usage_label)
        header_row.addWidget(self.export_pdf_button)
        header_row.addWidget(QLabel("模型"))
        header_row.addWidget(self.model_selector)
        header_row.addWidget(self.add_model_button)
        header_row.addWidget(self.delete_model_button)

        self.messages_area = QScrollArea()
        self.messages_area.setWidgetResizable(True)
        self.messages_container = QWidget()
        self.messages_layout = QVBoxLayout()
        self.messages_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.messages_container.setLayout(self.messages_layout)
        self.messages_area.setWidget(self.messages_container)

        self.attachments_widget = QWidget()
        self.attachments_layout = QHBoxLayout()
        self.attachments_layout.setContentsMargins(0, 0, 0, 0)
        self.attachments_layout.setSpacing(8)
        self.attachments_widget.setLayout(self.attachments_layout)
        self.attachments_widget.setVisible(False)

        self.attach_button = QToolButton()
        self.attach_button.setText("+")
        self.attach_button.setToolTip("添加文件")
        self.attach_button.clicked.connect(self.add_attachment)

        self.input_box = AttachmentInput()
        self.input_box.setPlaceholderText("输入任务，按 Ctrl+Enter 提交。可粘贴或拖拽文件/图片。")
        self.input_box.setMaximumHeight(120)
        self.input_box.installEventFilter(self)
        self.input_box.attachments_added.connect(self.add_attachment_paths)
        self.input_box.image_pasted.connect(self.add_pasted_image)
        self.input_box.textChanged.connect(self._refresh_context_indicator)

        self.context_button = QToolButton()
        self.context_button.setObjectName("ContextButton")
        self.context_button.setToolTip("背景信息窗口：\n0% 已用\n已用 0 标记，共 15k")
        self.context_button.clicked.connect(self.show_context_window)

        self.send_button = QPushButton("发送")
        self.send_button.clicked.connect(self.start_agent)
        self.stop_button = QPushButton("停止")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_agent)

        input_row = QHBoxLayout()
        input_row.addStretch(1)
        input_row.addWidget(self.attach_button)
        input_row.addWidget(self.input_box, 6)
        input_row.addWidget(self.context_button)
        input_row.addWidget(self.send_button)
        input_row.addWidget(self.stop_button)
        input_row.addStretch(1)

        chat_layout = QVBoxLayout()
        chat_layout.addLayout(header_row)
        chat_layout.addWidget(self.workspace_label)
        chat_layout.addWidget(self.messages_area, 1)
        chat_layout.addWidget(self.attachments_widget)
        chat_layout.addLayout(input_row)

        self.chat_panel = QWidget()
        self.chat_panel.setObjectName("ChatPanel")
        self.chat_panel.setLayout(chat_layout)

        content_layout = QHBoxLayout()
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        content_layout.addWidget(self.sidebar_panel)
        content_layout.addWidget(self.chat_panel, 1)

        window_layout = QVBoxLayout()
        window_layout.setContentsMargins(0, 0, 0, 0)
        window_layout.setSpacing(0)
        self.title_bar = TitleBar(self)
        window_layout.addWidget(self.title_bar)
        window_layout.addLayout(content_layout, 1)

        root = QWidget()
        root.setObjectName("Root")
        root.setLayout(window_layout)
        self.setCentralWidget(root)
        self.setStatusBar(QStatusBar())

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.input_box and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.start_agent()
                return True
        return super().eventFilter(watched, event)

    def _apply_style(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QWidget#Root { background: #0f1115; }
            QWidget#TitleBar {
                background: #1b1d20;
                border-bottom: 1px solid #2a2d33;
            }
            QLabel#WindowTitle {
                color: #f3f4f6;
                font-size: 14px;
                font-weight: 700;
            }
            QToolButton#TitleButton {
                background: transparent;
                color: #a9adb7;
                border: 0;
                border-radius: 6px;
                padding: 0;
                min-width: 32px;
                max-width: 32px;
                min-height: 28px;
                max-height: 28px;
                font-size: 17px;
            }
            QToolButton#TitleButton:hover { background: #2b2f36; color: #ffffff; }
            QToolButton#FolderButton {
                background: transparent;
                border: 0;
                border-radius: 6px;
                padding: 6px;
                min-width: 32px;
                max-width: 32px;
            }
            QToolButton#FolderButton:hover { background: #252b35; }
            QToolButton#CloseButton {
                background: transparent;
                color: #a9adb7;
                border: 0;
                border-radius: 6px;
                padding: 0;
                min-width: 32px;
                max-width: 32px;
                min-height: 28px;
                max-height: 28px;
                font-size: 18px;
            }
            QToolButton#CloseButton:hover { background: #ef4444; color: #ffffff; }
            QWidget#SidebarPanel {
                background: #14171d;
                border-right: 1px solid #272b33;
            }
            QWidget#ChatPanel { background: #0f1115; }
            QListWidget {
                background: #14171d;
                border: 0;
                padding: 8px;
                color: #d7dce5;
            }
            QListWidget::item { padding: 8px; border-radius: 6px; }
            QListWidget::item:selected { background: #252b35; color: #f9fafb; }
            QDialog, QMessageBox {
                background: #11141a;
                color: #eef2f8;
            }
            QDialog QLabel, QMessageBox QLabel {
                color: #eef2f8;
                background: transparent;
            }
            QDialog QLabel#Muted, QMessageBox QLabel#qt_msgbox_label {
                color: #c6cfdd;
            }
            QDialog QFrame {
                background: transparent;
            }
            QMessageBox QPushButton {
                min-width: 76px;
                min-height: 30px;
            }
            QLabel { color: #dce2eb; }
            QLabel#Muted { color: #8b93a3; }
            QLabel#ProjectTitle { font-size: 20px; font-weight: 700; }
            QLabel#UsageLabel {
                color: #9ca3af;
                background: #181b22;
                border: 1px solid #343a46;
                border-radius: 6px;
                padding: 6px 10px;
            }
            QTextBrowser#MarkdownView {
                background: transparent;
                border: 0;
                color: #e8edf5;
                font-size: 14px;
            }
            QPlainTextEdit, QLineEdit, QComboBox, QSpinBox {
                background: #181b22;
                color: #eef2f8;
                border: 1px solid #343a46;
                border-radius: 6px;
                padding: 8px;
                selection-background-color: #3b82f6;
                selection-color: #ffffff;
            }
            QLineEdit[echoMode="2"] {
                lineedit-password-character: 9679;
            }
            QLineEdit {
                placeholder-text-color: #8b93a3;
            }
            QComboBox {
                padding-right: 28px;
            }
            QComboBox::drop-down {
                width: 28px;
                border: 0;
            }
            QComboBox QAbstractItemView {
                background: #181b22;
                color: #eef2f8;
                border: 1px solid #3a4250;
                border-radius: 8px;
                padding: 6px;
                outline: 0;
                selection-background-color: #263244;
                selection-color: #ffffff;
            }
            QComboBox QAbstractItemView::item {
                min-height: 30px;
                padding: 7px 10px;
                color: #eef2f8;
            }
            QComboBox QAbstractItemView::item:hover,
            QComboBox QAbstractItemView::item:selected {
                background: #263244;
                color: #ffffff;
            }
            QPushButton, QToolButton {
                background: #252b35;
                color: #f8fafc;
                border: 0;
                border-radius: 6px;
                padding: 8px 14px;
                min-width: 34px;
            }
            QPushButton:disabled { background: #303541; color: #7b8494; }
            QPushButton:hover:!disabled, QToolButton:hover { background: #303846; }
            QToolButton#ContextButton {
                background: transparent;
                color: #c8d0dc;
                border: 1px solid transparent;
                border-radius: 6px;
                padding: 8px 10px;
                min-width: 86px;
            }
            QToolButton#ContextButton:hover {
                background: #252b35;
                border-color: #343a46;
            }
            QScrollArea {
                background: #0f1115;
                border: 0;
            }
            QScrollArea > QWidget > QWidget { background: #0f1115; }
            QFrame#MessageCard {
                background: #171a21;
                border: 1px solid #2a2f3a;
                border-radius: 8px;
            }
            QFrame#MessageCard[searchMatch="true"] {
                background: #202735;
                border: 1px solid #f59e0b;
            }
            QFrame#AttachmentCard {
                background: #1d222b;
                border: 1px solid #343a46;
                border-radius: 8px;
            }
            QFrame#CodeWorkCard {
                background: #1f1f1f;
                border: 1px solid #353535;
                border-radius: 8px;
            }
            QFrame#CodeBlock {
                background: #202020;
                border: 1px solid #303030;
                border-radius: 8px;
            }
            QWidget#CodeBlockHeader {
                background: #242424;
                border-top-left-radius: 8px;
                border-top-right-radius: 8px;
                border-bottom: 1px solid #333333;
            }
            QLabel#CodeBlockLanguage {
                color: #b7b7b7;
                font-size: 12px;
            }
            QPlainTextEdit#CodeBlockEditor {
                background: #202020;
                color: #f0f0f0;
                border: 0;
                border-radius: 0;
                padding: 12px;
                selection-background-color: #3b82f6;
            }
            QToolButton#CodeCopyButton {
                background: transparent;
                color: #b7b7b7;
                border: 0;
                padding: 3px 8px;
                min-width: 40px;
            }
            QToolButton#CodeCopyButton:hover {
                background: #343434;
                color: #ffffff;
            }
            QLabel#CodeIcon {
                background: #111111;
                color: #e5e7eb;
                border-radius: 8px;
                font-size: 20px;
                font-weight: 700;
            }
            QLabel#CodeTitle {
                color: #f9fafb;
                font-size: 15px;
                font-weight: 700;
            }
            QLabel#CodeAdded { color: #22c55e; }
            QLabel#CodeRemoved { color: #ef4444; }
            QLabel#AttachmentName {
                color: #dce2eb;
                font-size: 11px;
            }
            QToolButton#AttachmentRemove {
                background: #343a46;
                color: #f9fafb;
                border-radius: 10px;
                padding: 0;
                min-width: 20px;
                max-width: 20px;
                min-height: 20px;
                max-height: 20px;
            }
            QStatusBar {
                background: #101318;
                color: #8b93a3;
                border-top: 1px solid #272b33;
            }
            QToolTip {
                background: #e5e5e5;
                color: #222222;
                border: 0;
                border-radius: 10px;
                padding: 10px 14px;
                font-size: 14px;
            }
            QDialog#SearchDialog {
                background: #1f1f1f;
                border: 1px solid #3a3a3a;
                border-radius: 22px;
            }
            QDialog#SearchDialog QLineEdit {
                background: #2a2a2a;
                color: #f1f1f1;
                border: 1px solid #454545;
                border-radius: 16px;
                padding: 12px 14px;
                font-size: 18px;
            }
            QDialog#SearchDialog QListWidget {
                background: #1f1f1f;
                border: 0;
                color: #d6d6d6;
                font-size: 14px;
            }
            QDialog#SearchDialog QListWidget::item {
                background: transparent;
                border-radius: 12px;
                padding: 10px 14px;
            }
            QDialog#SearchDialog QListWidget::item:selected {
                background: #383838;
                color: #ffffff;
            }
            """
        )

    def toggle_sidebar(self) -> None:
        next_visible = not self.sidebar_panel.isVisible()
        self.sidebar_panel.setVisible(next_visible)
        if hasattr(self, "title_bar"):
            self.title_bar.sidebar_button.setToolTip("收起侧边栏" if next_visible else "展开侧边栏")

    def open_workspace(self) -> None:
        project = self._active_project()
        if project is None or not project.workspace:
            QMessageBox.information(self, "没有工作目录", "当前没有可打开的工作目录。")
            return
        path = Path(project.workspace)
        if not path.exists():
            QMessageBox.warning(self, "目录不存在", f"工作目录不存在：\n{project.workspace}")
            return
        os.startfile(str(path))

    def open_search_dialog(self) -> None:
        dialog = SearchDialog(self.state, self)
        dialog.conversation_selected.connect(self._open_search_result)
        dialog.exec()

    def _open_search_result(self, project_id: str, conversation_id: str, message_index: int, query: str) -> None:
        is_current_conversation = (
            self.state.active_project_id == project_id
            and self.state.active_conversation_id == conversation_id
        )
        if is_current_conversation:
            self._scroll_to_search_match(message_index, query)
            return
        self.state.active_project_id = project_id
        self.state.active_conversation_id = conversation_id
        self._save_and_refresh(load_conversation=True, scroll_to_bottom=False)
        self._scroll_to_search_match(message_index, query)

    def create_project(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择项目工作目录")
        if not folder:
            return
        path = Path(folder)
        project = ProjectRecord(
            id=new_id("project"),
            name=path.name or "未命名项目",
            workspace=str(path),
            conversations=[],
        )
        conversation = ConversationRecord(id=new_id("chat"), title="新对话")
        project.conversations.append(conversation)
        self.state.projects.append(project)
        self.state.active_project_id = project.id
        self.state.active_conversation_id = conversation.id
        self._save_and_refresh()

    def create_conversation(self) -> None:
        project = self._active_project()
        if project is None:
            QMessageBox.information(self, "没有项目", "请先新建或选择一个项目。")
            return
        conversation = ConversationRecord(id=new_id("chat"), title="新对话")
        project.conversations.append(conversation)
        self.state.active_conversation_id = conversation.id
        self._save_and_refresh()

    def delete_conversation(self) -> None:
        project = self._active_project()
        conversation = self._active_conversation()
        if project is None or conversation is None:
            QMessageBox.information(self, "没有对话", "当前没有可删除的对话。")
            return
        title = self._conversation_title(conversation)
        reply = QMessageBox.question(
            self,
            "删除对话",
            f"确定删除对话“{title}”吗？\n\n这会删除本应用保存的这段对话历史。",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        project.conversations = [item for item in project.conversations if item.id != conversation.id]
        if project.conversations:
            self.state.active_conversation_id = project.conversations[0].id
        else:
            new_conversation = ConversationRecord(id=new_id("chat"), title="新对话")
            project.conversations.append(new_conversation)
            self.state.active_conversation_id = new_conversation.id
        self._save_and_refresh()

    def add_model(self) -> None:
        dialog = AddModelDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name, base_url, env_var, session_key = dialog.values()
        if not name or not base_url:
            QMessageBox.warning(self, "缺少配置", "模型名称和 Base URL 必填。")
            return
        model = ModelProfile(id=new_id("model"), name=name, base_url=base_url.rstrip("/"), env_var=env_var)
        self.state.models.append(model)
        self.state.selected_model_id = model.id
        if session_key:
            self.session_api_keys[model.id] = session_key
        self._save_and_refresh()

    def delete_model(self) -> None:
        if len(self.state.models) <= 1:
            QMessageBox.information(self, "无法删除", "至少需要保留一个模型。")
            return
        model = self._selected_model()
        reply = QMessageBox.question(
            self,
            "删除模型",
            f"确定删除模型 {model.name} 吗？\n\n这只会删除本应用保存的模型配置，不会删除任何环境变量或 API key。",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.state.models = [item for item in self.state.models if item.id != model.id]
        self.session_api_keys.pop(model.id, None)
        if self.state.selected_model_id == model.id:
            self.state.selected_model_id = self.state.models[0].id
        self._save_and_refresh()

    def export_conversation_pdf(self) -> None:
        project = self._active_project()
        conversation = self._active_conversation()
        if project is None or conversation is None:
            QMessageBox.information(self, "无法导出", "当前没有可导出的对话。")
            return
        default_name = f"{self._conversation_title(conversation)}.pdf".replace("/", "_").replace("\\", "_")
        target, _ = QFileDialog.getSaveFileName(self, "导出当前对话", default_name, "PDF Files (*.pdf)")
        if not target:
            return
        if not target.lower().endswith(".pdf"):
            target += ".pdf"
        try:
            self._write_conversation_pdf(Path(target), project, conversation)
        except Exception as exc:
            QMessageBox.critical(self, "导出失败", str(exc))
            return
        QMessageBox.information(self, "导出完成", f"已导出到：\n{target}")

    def _write_conversation_pdf(self, target: Path, project: ProjectRecord, conversation: ConversationRecord) -> None:
        markdown = self._conversation_export_markdown(project, conversation)
        writer = QPdfWriter(str(target))
        writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        writer.setResolution(96)
        painter = QPainter(writer)
        if not painter.isActive():
            raise RuntimeError("无法创建 PDF 写入器。")
        try:
            self._paint_markdown_pdf(painter, writer, markdown)
        finally:
            painter.end()

    def _paint_markdown_pdf(self, painter: QPainter, writer: QPdfWriter, markdown: str) -> None:
        margin = 72
        footer_height = 32
        page_width = writer.width()
        page_height = writer.height()
        content_width = page_width - margin * 2
        bottom_limit = page_height - margin - footer_height
        y = margin
        page_number = 1

        def draw_footer() -> None:
            painter.save()
            painter.setPen(QColor("#5f6b7a"))
            painter.setFont(QFont("Microsoft YaHei", 9))
            painter.drawText(QRectF(margin, page_height - margin, content_width, footer_height), Qt.AlignmentFlag.AlignRight, str(page_number))
            painter.restore()

        def new_page() -> None:
            nonlocal y, page_number
            draw_footer()
            writer.newPage()
            page_number += 1
            y = margin

        for raw_line in markdown.splitlines():
            line = raw_line.rstrip()
            if not line:
                y += 12
                if y > bottom_limit:
                    new_page()
                continue

            if line == "---":
                if y + 18 > bottom_limit:
                    new_page()
                painter.save()
                painter.setPen(QColor("#d7dde7"))
                painter.drawLine(margin, int(y + 8), margin + content_width, int(y + 8))
                painter.restore()
                y += 24
                continue

            font = QFont("Microsoft YaHei", 11)
            color = QColor("#111827")
            display = line
            if line.startswith("# "):
                font.setPointSize(20)
                font.setBold(True)
                display = line[2:].strip()
                y += 8
            elif line.startswith("## "):
                font.setPointSize(15)
                font.setBold(True)
                display = line[3:].strip()
                y += 6
            elif line.startswith("- "):
                display = "• " + line[2:].strip()
            elif line.startswith("    ") or line.startswith("```"):
                font = QFont("Consolas", 10)
                color = QColor("#1f2937")

            painter.setFont(font)
            painter.setPen(color)
            metrics = QFontMetrics(font)
            rect = metrics.boundingRect(
                QRectF(0, 0, content_width, 10000).toRect(),
                int(Qt.TextFlag.TextWordWrap),
                display,
            )
            block_height = max(metrics.height(), rect.height()) + 8
            if y + block_height > bottom_limit and y > margin:
                new_page()

            painter.drawText(
                QRectF(margin, y, content_width, block_height),
                int(Qt.TextFlag.TextWordWrap),
                display,
            )
            y += block_height

        draw_footer()

    def _conversation_export_markdown(self, project: ProjectRecord, conversation: ConversationRecord) -> str:
        model = self._selected_model()
        lines = [
            f"# {self._conversation_title(conversation)}",
            "",
            f"- 工作目录：`{project.workspace}`",
            f"- 当前模型：`{model.name}`",
            f"- 导出时间：北京时间 {beijing_time_label()}",
            f"- 当前模型用量：{self._conversation_usage_text(conversation, model.name)}",
            "",
            "---",
            "",
        ]
        for message in conversation.messages:
            speaker = "用户" if message.role == "user" else "Agent"
            lines.extend([f"## {speaker} · 北京时间 {beijing_time_label(message.created_at)}", ""])
            lines.extend([message.content or "", ""])
            if message.attachments:
                lines.append("附件：")
                for attachment in message.attachments:
                    lines.append(f"- `{Path(attachment).name}`")
                lines.append("")
            if message.elapsed_seconds is not None:
                lines.append(f"用时：{message.elapsed_seconds:.1f}s")
                lines.append("")
            if message.code_changes:
                lines.append("代码工作：")
                for change in message.code_changes:
                    lines.append(
                        f"- 已编辑 `{change.get('path', '')}` "
                        f"+{int(change.get('added', 0) or 0)} "
                        f"-{int(change.get('removed', 0) or 0)}"
                    )
                lines.append("")
            lines.append("---")
            lines.append("")
        return "\n".join(lines)

    def _conversation_usage_text(self, conversation: ConversationRecord, model_name: str) -> str:
        total = 0
        estimated = 0
        for message in conversation.messages:
            if message.role == "assistant" and message.model_name == model_name:
                total += int(message.token_usage.get("total_tokens", 0) or 0)
            elif message.model_name == model_name or (message.role == "user" and not message.model_name):
                estimated += max(1, len(message.content) // 4)
        return f"{total} tokens" if total else f"估算 {estimated} tokens"

    def add_attachment(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "添加文件")
        if not files:
            return
        self.add_attachment_paths([Path(file_name) for file_name in files])

    def add_attachment_paths(self, paths: list[Path]) -> None:
        added = 0
        for path in paths:
            if not path.exists():
                continue
            if path not in self.pending_attachments:
                self.pending_attachments.append(path)
                added += 1
        self._refresh_attachment_label()
        if added:
            self._refresh_context_indicator()
            self._refresh_status()

    def add_pasted_image(self, image_data) -> None:
        image = image_data if isinstance(image_data, QImage) else None
        if image is None and hasattr(image_data, "toImage"):
            image = image_data.toImage()
        if image is None or image.isNull():
            QMessageBox.warning(self, "无法添加图片", "剪贴板中的图片无法读取。")
            return
        target = attachments_dir() / f"pasted_{time.strftime('%Y%m%d_%H%M%S')}_{new_id('img')}.png"
        if not image.save(str(target), "PNG"):
            QMessageBox.warning(self, "无法添加图片", "图片保存失败。")
            return
        self.add_attachment_paths([target])

    def start_agent(self) -> None:
        project = self._active_project()
        conversation = self._active_conversation()
        if project is None or conversation is None:
            QMessageBox.warning(self, "没有对话", "请先从左侧新建项目和对话。")
            return
        task = self.input_box.toPlainText().strip()
        if not task:
            QMessageBox.warning(self, "缺少任务", "请先输入要交给 agent 的任务。")
            return
        llm_config = self._current_llm_config()
        if not llm_config.api_key:
            QMessageBox.warning(self, "缺少 API key", "请先设置所选模型对应的环境变量。")
            return

        sent_attachments = [str(path) for path in self.pending_attachments]
        image_paths = [str(path) for path in self.pending_attachments if self._is_image_file(path)]
        contextual_task = self._task_with_history(task, conversation)
        full_task = self._task_with_attachments(contextual_task, Path(project.workspace))
        user_message = MessageRecord(
            role="user",
            content=task,
            created_at=beijing_now_iso(),
            attachments=sent_attachments,
        )
        assistant_message = MessageRecord(
            role="assistant",
            content="运行中...",
            created_at=beijing_now_iso(),
            model_name=llm_config.model,
        )
        conversation.messages.extend([user_message, assistant_message])
        if conversation.title == "新对话":
            conversation.title = self._make_title(task)
        self.active_assistant_message = assistant_message
        self.active_code_changes = {}
        self.active_token_usage = {}
        self.pending_attachments.clear()
        self.input_box.clear()
        self._refresh_attachment_label()
        self._refresh_context_indicator()
        self._save_and_refresh(load_conversation=True)
        self._append_runtime_log("system", f"workspace={project.workspace}")
        self._append_runtime_log("system", f"model={llm_config.model}")

        self.worker = AgentWorker(full_task, project.workspace, self.max_steps.value(), llm_config, image_paths)
        self.worker.event.connect(self._append_runtime_log)
        self.worker.finished.connect(self._agent_finished)
        self.worker.failed.connect(self._agent_failed)
        self.thread = threading.Thread(target=self.worker.run, name="coding-agent-worker", daemon=True)
        self.thread.start()

        self.send_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self._refresh_status("运行中")

    def stop_agent(self) -> None:
        if self.worker is not None:
            self.worker.stop_requested.set()
            self._append_runtime_log("system", "已请求停止，当前模型请求或命令结束后会退出。")
        self.stop_button.setEnabled(False)
        self._refresh_status("停止中")

    def _agent_finished(self, answer: str, elapsed_seconds: float) -> None:
        if self.active_assistant_message is not None:
            self.active_assistant_message.content = answer
            self.active_assistant_message.elapsed_seconds = elapsed_seconds
            self.active_assistant_message.code_changes = list(self.active_code_changes.values())
            self.active_assistant_message.token_usage = self.active_token_usage
        self._finish_run_ui(elapsed_seconds)

    def _agent_failed(self, message: str, elapsed_seconds: float) -> None:
        self._append_runtime_log("error", message)
        if self.active_assistant_message is not None:
            self.active_assistant_message.content = f"运行失败：{message}"
            self.active_assistant_message.elapsed_seconds = elapsed_seconds
            self.active_assistant_message.code_changes = list(self.active_code_changes.values())
            self.active_assistant_message.token_usage = self.active_token_usage
        self._finish_run_ui(elapsed_seconds)

    def _finish_run_ui(self, elapsed_seconds: float) -> None:
        self.send_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.thread = None
        self.worker = None
        self._save_and_refresh(load_conversation=True)
        self._refresh_context_indicator()
        self._refresh_status(f"完成，用时 {elapsed_seconds:.1f}s")

    def _append_runtime_log(self, kind: str, message: str) -> None:
        if self.active_assistant_message is not None:
            self.active_assistant_message.logs.append({"kind": kind, "message": message})
            self._record_code_change(kind, message)
            self._record_token_usage(kind, message)
        if self.active_log_box is not None:
            self.active_log_box.appendPlainText(f"[{kind}]\n{message}\n")
            self.active_log_box.verticalScrollBar().setValue(self.active_log_box.verticalScrollBar().maximum())
            self._scroll_messages_to_bottom()
        if kind == "usage":
            self._refresh_usage_label()

    def _load_active_conversation(self, scroll_to_bottom: bool = True) -> None:
        project = self._active_project()
        conversation = self._active_conversation()
        self._clear_messages()
        if project is None:
            self.project_title.setText("没有项目")
            self.workspace_label.setText("从左侧新建项目开始")
            self._refresh_context_indicator()
            return
        if conversation is None:
            self.project_title.setText(project.name)
            self.workspace_label.setText(project.workspace)
            self._add_empty_message("这个项目还没有对话。")
            self._refresh_context_indicator()
            return
        self.project_title.setText(self._conversation_title(conversation))
        self.workspace_label.setText(project.workspace)
        self._refresh_usage_label()
        for message in conversation.messages:
            self._add_message_widget(message)
        self.messages_layout.addStretch(1)
        if scroll_to_bottom:
            self._scroll_messages_to_bottom()
        self._refresh_context_indicator()

    def _add_message_widget(self, message: MessageRecord) -> None:
        frame = QFrame()
        frame.setObjectName("MessageCard")
        frame.setProperty("searchMatch", False)
        frame_layout = QVBoxLayout()
        frame.setLayout(frame_layout)

        who = "你" if message.role == "user" else "Agent"
        header = QLabel(f"{who} · 北京时间 {beijing_time_label(message.created_at)}")
        header.setObjectName("Muted")
        if message.role == "assistant" and message.content != "运行中...":
            body = self._answer_body_widget(message.content)
        else:
            body = MarkdownView(message.content, render_markdown=False)
        frame_layout.addWidget(header)
        frame_layout.addWidget(body)

        if message.attachments:
            frame_layout.addWidget(self._message_attachments_widget(message.attachments))

        if message.role == "assistant":
            if message.elapsed_seconds is not None:
                frame_layout.addWidget(QLabel(f"用时 {message.elapsed_seconds:.1f}s"))
            if message.code_changes:
                frame_layout.addWidget(self._code_work_card(message.code_changes))
            is_running_message = message is self.active_assistant_message and message.content == "运行中..."
            if message.logs or is_running_message:
                toggle = QToolButton()
                toggle.setText("运行日志")
                toggle.setCheckable(True)
                toggle.setChecked(is_running_message)
                log_box = QPlainTextEdit()
                log_box.setReadOnly(True)
                log_box.setFont(QFont("Consolas", 9))
                log_box.setPlainText(self._format_logs(message.logs))
                log_box.setVisible(is_running_message)
                toggle.toggled.connect(log_box.setVisible)
                frame_layout.addWidget(toggle)
                frame_layout.addWidget(log_box)
                if message is self.active_assistant_message:
                    self.active_log_box = log_box
                    self.active_log_toggle = toggle

        self.messages_layout.addWidget(frame)
        self.message_frames.append(frame)

    def _answer_body_widget(self, content: str) -> QWidget:
        wrapper = QWidget()
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        wrapper.setLayout(layout)

        blocks = self._split_markdown_code_blocks(content)
        for block_type, value, language in blocks:
            if block_type == "code":
                layout.addWidget(CodeBlockWidget(value, language))
            elif value.strip():
                layout.addWidget(MarkdownView(value))
        return wrapper

    def _split_markdown_code_blocks(self, content: str) -> list[tuple[str, str, str]]:
        stripped = content.strip()
        if self._looks_like_json(stripped):
            return [("code", self._pretty_json(stripped), "json")]

        blocks: list[tuple[str, str, str]] = []
        cursor = 0
        pattern = re.compile(r"```([A-Za-z0-9_+\-.#]*)[ \t]*\n(.*?)```", re.DOTALL)
        for match in pattern.finditer(content):
            before = content[cursor:match.start()]
            if before:
                blocks.append(("markdown", before, ""))
            language = match.group(1).strip() or self._guess_code_language(match.group(2))
            blocks.append(("code", match.group(2).rstrip("\n"), language))
            cursor = match.end()
        after = content[cursor:]
        if after:
            blocks.append(("markdown", after, ""))
        return blocks or [("markdown", content, "")]

    def _looks_like_json(self, content: str) -> bool:
        if not ((content.startswith("{") and content.endswith("}")) or (content.startswith("[") and content.endswith("]"))):
            return False
        try:
            json.loads(content)
        except json.JSONDecodeError:
            return False
        return True

    def _pretty_json(self, content: str) -> str:
        try:
            return json.dumps(json.loads(content), ensure_ascii=False, indent=2)
        except json.JSONDecodeError:
            return content

    def _guess_code_language(self, code: str) -> str:
        stripped = code.strip()
        if self._looks_like_json(stripped):
            return "json"
        if "def " in code or "import " in code:
            return "python"
        if "#include" in code or "int main" in code:
            return "c"
        return "text"

    def _add_empty_message(self, text: str) -> None:
        label = QLabel(text)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setObjectName("Muted")
        self.messages_layout.addWidget(label, 1)

    def _clear_messages(self) -> None:
        self.active_log_box = None
        self.active_log_toggle = None
        self.message_frames = []
        while self.messages_layout.count():
            item = self.messages_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _scroll_to_search_match(self, message_index: int, query: str) -> None:
        def locate() -> None:
            if 0 <= message_index < len(self.message_frames):
                frame = self.message_frames[message_index]
                if self._qt_object_deleted(frame):
                    return
                self.messages_area.ensureWidgetVisible(frame, 0, 24)
                self._highlight_search_match(frame, query)
                return
            bar = self.messages_area.verticalScrollBar()
            bar.setValue(bar.minimum())

        QTimer.singleShot(120, locate)

    def _highlight_search_match(self, frame: QFrame, query: str) -> None:
        if self._qt_object_deleted(frame):
            return
        frame.setProperty("searchMatch", True)
        self._repolish(frame)
        self._set_text_highlights(frame, query)

        def clear() -> None:
            if self._qt_object_deleted(frame):
                return
            frame.setProperty("searchMatch", False)
            self._repolish(frame)
            self._set_text_highlights(frame, "")

        QTimer.singleShot(5000, clear)

    def _set_text_highlights(self, root: QWidget, query: str) -> None:
        if self._qt_object_deleted(root):
            return
        editors = root.findChildren(QTextEdit) + root.findChildren(QPlainTextEdit)
        for editor in editors:
            if self._qt_object_deleted(editor):
                continue
            selections: list[QTextEdit.ExtraSelection] = []
            if query:
                cursor = QTextCursor(editor.document())
                fmt = QTextCharFormat()
                fmt.setBackground(QColor("#f59e0b"))
                fmt.setForeground(QColor("#111827"))
                while True:
                    cursor = editor.document().find(query, cursor)
                    if cursor.isNull():
                        break
                    selection = QTextEdit.ExtraSelection()
                    selection.cursor = cursor
                    selection.format = fmt
                    selections.append(selection)
            editor.setExtraSelections(selections)

    def _repolish(self, widget: QWidget) -> None:
        if self._qt_object_deleted(widget):
            return
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()

    def _qt_object_deleted(self, widget: QObject) -> bool:
        return sip.isdeleted(widget)

    def _scroll_messages_to_bottom(self) -> None:
        def scroll_once() -> None:
            bar = self.messages_area.verticalScrollBar()
            bar.setValue(bar.maximum())

        scroll_once()
        QTimer.singleShot(0, scroll_once)
        QTimer.singleShot(80, scroll_once)

    def _refresh_project_list(self) -> None:
        self.sidebar.clear()
        for project in self.state.projects:
            project_item = QListWidgetItem(f"▾ {project.name}")
            project_item.setData(Qt.ItemDataRole.UserRole, ("project", project.id))
            self.sidebar.addItem(project_item)
            for conversation in project.conversations:
                title = f"   {self._conversation_title(conversation)}"
                chat_item = QListWidgetItem(title)
                chat_item.setData(Qt.ItemDataRole.UserRole, ("conversation", project.id, conversation.id))
                self.sidebar.addItem(chat_item)

    def _refresh_model_selector(self) -> None:
        self.model_selector.blockSignals(True)
        self.model_selector.clear()
        for model in self.state.models:
            self.model_selector.addItem(model.name, model.id)
        index = self.model_selector.findData(self.state.selected_model_id)
        self.model_selector.setCurrentIndex(max(index, 0))
        self.model_selector.blockSignals(False)

    def _refresh_attachment_label(self) -> None:
        while self.attachments_layout.count():
            item = self.attachments_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.attachments_widget.setVisible(bool(self.pending_attachments))
        for path in self.pending_attachments:
            self.attachments_layout.addWidget(self._attachment_preview(path))
        self.attachments_layout.addStretch(1)

    def _attachment_preview(self, path: Path) -> QWidget:
        card = QFrame()
        card.setObjectName("AttachmentCard")
        card.setFixedSize(132, 112 if self._is_image_file(path) else 56)

        layout = QVBoxLayout()
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(4)
        card.setLayout(layout)

        top_row = QHBoxLayout()
        name = QLabel(path.name)
        name.setObjectName("AttachmentName")
        name.setWordWrap(False)
        name.setToolTip(str(path))
        remove = QToolButton()
        remove.setObjectName("AttachmentRemove")
        remove.setText("×")
        remove.setToolTip("移除附件")
        remove.clicked.connect(lambda: self.remove_attachment(path))
        top_row.addWidget(name, 1)
        top_row.addWidget(remove)
        layout.addLayout(top_row)

        if self._is_image_file(path):
            preview = QLabel()
            preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pixmap = QPixmap(str(path))
            if not pixmap.isNull():
                preview.setPixmap(
                    pixmap.scaled(
                        112,
                        72,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
            else:
                preview.setText("图片")
            layout.addWidget(preview, 1)
        else:
            file_label = QLabel(path.suffix.lower().lstrip(".") or "file")
            file_label.setObjectName("Muted")
            layout.addWidget(file_label)
        return card

    def _message_attachments_widget(self, attachments: list[str]) -> QWidget:
        widget = QWidget()
        layout = QHBoxLayout()
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(8)
        widget.setLayout(layout)
        for value in attachments:
            path = Path(value)
            if self._is_image_file(path):
                layout.addWidget(self._sent_image_preview(path))
            else:
                layout.addWidget(self._sent_file_preview(path))
        layout.addStretch(1)
        return widget

    def _sent_image_preview(self, path: Path) -> QWidget:
        card = QFrame()
        card.setObjectName("AttachmentCard")
        card.setFixedSize(148, 116)
        layout = QVBoxLayout()
        layout.setContentsMargins(8, 8, 8, 8)
        card.setLayout(layout)

        preview = QLabel()
        preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview.setToolTip(str(path))
        pixmap = QPixmap(str(path))
        if not pixmap.isNull():
            preview.setPixmap(
                pixmap.scaled(
                    128,
                    92,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        else:
            preview.setText(path.name)
        layout.addWidget(preview, 1)
        return card

    def _sent_file_preview(self, path: Path) -> QWidget:
        card = QFrame()
        card.setObjectName("AttachmentCard")
        card.setFixedSize(148, 48)
        layout = QVBoxLayout()
        layout.setContentsMargins(8, 8, 8, 8)
        card.setLayout(layout)
        name = QLabel(path.name)
        name.setObjectName("AttachmentName")
        name.setToolTip(str(path))
        layout.addWidget(name)
        return card

    def _code_work_card(self, changes: list[dict[str, int | str]]) -> QWidget:
        card = QFrame()
        card.setObjectName("CodeWorkCard")
        layout = QHBoxLayout()
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(12)
        card.setLayout(layout)

        icon = QLabel("⊞")
        icon.setObjectName("CodeIcon")
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setFixedSize(48, 48)
        layout.addWidget(icon)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(4)
        title = QLabel(self._code_change_title(changes))
        title.setObjectName("CodeTitle")
        stats_row = QHBoxLayout()
        stats_row.setSpacing(8)
        added = QLabel(f"+{sum(int(item.get('added', 0)) for item in changes)}")
        removed = QLabel(f"-{sum(int(item.get('removed', 0)) for item in changes)}")
        added.setObjectName("CodeAdded")
        removed.setObjectName("CodeRemoved")
        stats_row.addWidget(added)
        stats_row.addWidget(removed)
        stats_row.addStretch(1)
        text_layout.addWidget(title)
        text_layout.addLayout(stats_row)
        layout.addLayout(text_layout, 1)
        return card

    def _code_change_title(self, changes: list[dict[str, int | str]]) -> str:
        files = [str(item.get("path", "")) for item in changes if item.get("path")]
        if not files:
            return "已编辑代码"
        if len(files) == 1:
            return f"已编辑 {Path(files[0]).name}"
        return f"已编辑 {len(files)} 个文件"

    def remove_attachment(self, path: Path) -> None:
        self.pending_attachments = [item for item in self.pending_attachments if item != path]
        self._refresh_attachment_label()
        self._refresh_context_indicator()
        self._refresh_status()

    def _is_image_file(self, path: Path) -> bool:
        return path.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}

    def _sidebar_item_clicked(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data:
            return
        if data[0] == "project":
            self.state.active_project_id = data[1]
            project = self._active_project()
            if project and project.conversations:
                self.state.active_conversation_id = project.conversations[0].id
        elif data[0] == "conversation":
            self.state.active_project_id = data[1]
            self.state.active_conversation_id = data[2]
        self._save_and_refresh(load_conversation=True)

    def _model_changed(self) -> None:
        model_id = self.model_selector.currentData()
        if model_id:
            self.state.selected_model_id = str(model_id)
            self.store.save(self.state)
            self._refresh_usage_label()
            self._refresh_context_indicator()
            self._refresh_status()

    def _active_project(self) -> ProjectRecord | None:
        for project in self.state.projects:
            if project.id == self.state.active_project_id:
                return project
        return self.state.projects[0] if self.state.projects else None

    def _active_conversation(self) -> ConversationRecord | None:
        project = self._active_project()
        if project is None:
            return None
        for conversation in project.conversations:
            if conversation.id == self.state.active_conversation_id:
                return conversation
        return project.conversations[0] if project.conversations else None

    def _selected_model(self) -> ModelProfile:
        model_id = self.model_selector.currentData() or self.state.selected_model_id
        for model in self.state.models:
            if model.id == model_id:
                return model
        return self.state.models[0]

    def _current_llm_config(self) -> LLMConfig:
        model = self._selected_model()
        key = self.session_api_keys.get(model.id) or os.environ.get(model.env_var, "")
        return LLMConfig(api_key=key, base_url=model.base_url.rstrip("/"), model=model.name)

    def _task_with_history(self, task: str, conversation: ConversationRecord) -> str:
        context = self._conversation_context_prompt(conversation)
        if not context:
            return task
        return "\n\n".join([context, "当前任务：", task])

    def _conversation_context_prompt(self, conversation: ConversationRecord, max_messages: int = 12) -> str:
        history = [message for message in conversation.messages if message.content.strip()]
        if not history:
            return ""
        lines = ["以下是当前对话的历史上下文，请在回答时保持连续性："]
        for message in history[-max_messages:]:
            role = "用户" if message.role == "user" else "Agent"
            content = " ".join(message.content.strip().split())
            if len(content) > 1800:
                content = content[:1800] + "...[已截断]"
            if message.attachments:
                names = ", ".join(Path(path).name for path in message.attachments[:6])
                content = f"{content}\n附件：{names}".strip()
            lines.append(f"[{role}] {content}")
        return "\n".join(lines)

    def _task_with_attachments(self, task: str, workspace: Path) -> str:
        if not self.pending_attachments:
            return task
        parts = [task, "\n\n用户附加了以下文件："]
        for path in self.pending_attachments:
            label = self._attachment_label(path, workspace)
            suffix = path.suffix.lower()
            if suffix in {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}:
                parts.append(f"\n--- {label} ---\n这是一个图片附件，已随本次消息以视觉输入发送给模型。")
                continue
            try:
                content = path.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                parts.append(f"\n文件 {path.name} 读取失败：{exc}")
                continue
            parts.append(f"\n--- {label} ---\n{content[:20000]}")
            if len(content) > 20000:
                parts.append("\n[内容过长，已截断]")
        return "\n".join(parts)

    def _attachment_label(self, path: Path, workspace: Path) -> str:
        try:
            return str(path.resolve().relative_to(workspace.resolve()))
        except ValueError:
            return path.name

    def _format_logs(self, logs: list[dict[str, str]]) -> str:
        return "\n".join(f"[{item.get('kind', '')}]\n{item.get('message', '')}\n" for item in logs)

    def _record_code_change(self, kind: str, message: str) -> None:
        if kind != "tool":
            return
        tool_name, args = self._parse_tool_call(message)
        if tool_name not in {"write_file", "append_file"}:
            return
        path = str(args.get("path", "")).strip()
        if not path:
            return
        added = len(str(args.get("content", "")).splitlines())
        current = self.active_code_changes.setdefault(path, {"path": path, "added": 0, "removed": 0})
        current["added"] = int(current.get("added", 0)) + added

    def _parse_tool_call(self, message: str) -> tuple[str, dict]:
        open_paren = message.find("(")
        close_paren = message.rfind(")")
        if open_paren <= 0 or close_paren <= open_paren:
            return message.strip(), {}
        tool_name = message[:open_paren].strip()
        try:
            args = json.loads(message[open_paren + 1:close_paren])
        except json.JSONDecodeError:
            args = {}
        return tool_name, args if isinstance(args, dict) else {}

    def _record_token_usage(self, kind: str, message: str) -> None:
        if kind != "usage":
            return
        try:
            usage = json.loads(message)
        except json.JSONDecodeError:
            return
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            self.active_token_usage[key] = self.active_token_usage.get(key, 0) + int(usage.get(key, 0) or 0)

    def _refresh_usage_label(self) -> None:
        conversation = self._active_conversation()
        model = self._selected_model() if self.state.models else None
        if conversation is None or model is None:
            self.usage_label.setText("用量 0 tokens")
            return
        total = 0
        estimated = 0
        for message in conversation.messages:
            if message.role == "assistant" and message.model_name == model.name:
                total += int(message.token_usage.get("total_tokens", 0) or 0)
            elif message.model_name == model.name or (message.role == "user" and not message.model_name):
                estimated += max(1, len(message.content) // 4)
        if self.active_assistant_message is not None and self.active_assistant_message.model_name == model.name:
            total += int(self.active_token_usage.get("total_tokens", 0) or 0)
        if total:
            self.usage_label.setText(f"用量 {total} tokens")
        else:
            self.usage_label.setText(f"估算 {estimated} tokens")

    def _refresh_context_indicator(self) -> None:
        if not hasattr(self, "context_button"):
            return
        used_chars, limit_chars = self._context_window_numbers()
        used_tokens = max(0, used_chars // 4)
        total_tokens = max(1, limit_chars // 4)
        percent = min(100, round(used_chars * 100 / max(1, limit_chars)))
        state = "高" if percent >= 85 else "中" if percent >= 45 else "低"
        self.context_button.setText(f"{percent}% {state}")
        self.context_button.setToolTip(
            "背景信息窗口：\n"
            f"{percent}% 已用\n"
            f"已用 {self._format_token_count(used_tokens)} 标记，共 {self._format_token_count(total_tokens)}"
        )

    def show_context_window(self) -> None:
        used_chars, limit_chars = self._context_window_numbers()
        used_tokens = max(0, used_chars // 4)
        total_tokens = max(1, limit_chars // 4)
        percent = min(100, round(used_chars * 100 / max(1, limit_chars)))
        QMessageBox.information(
            self,
            "背景信息窗口",
            "背景信息窗口：\n\n"
            f"{percent}% 已用\n"
            f"已用 {self._format_token_count(used_tokens)} 标记，共 {self._format_token_count(total_tokens)}\n\n"
            "统计包含当前对话历史、输入框内容和待发送附件的近似上下文占用。"
        )

    def _context_window_numbers(self) -> tuple[int, int]:
        conversation = self._active_conversation()
        current_input = self.input_box.toPlainText() if hasattr(self, "input_box") else ""
        history = self._conversation_context_prompt(conversation) if conversation is not None else ""
        used_chars = len(history) + len(current_input) + self._pending_attachment_context_chars()
        return used_chars, CONTEXT_CHAR_LIMIT

    def _pending_attachment_context_chars(self) -> int:
        total = 0
        for path in self.pending_attachments:
            if self._is_image_file(path):
                total += 4000
                continue
            try:
                total += min(path.stat().st_size, 20000)
            except OSError:
                total += len(path.name)
        return total

    def _format_token_count(self, count: int) -> str:
        if count >= 1000:
            return f"{count / 1000:.1f}k".replace(".0k", "k")
        return str(count)

    def _conversation_title(self, conversation: ConversationRecord) -> str:
        return conversation_title(conversation)

    def _make_title(self, text: str, limit: int = 12) -> str:
        return short_title(text, limit)

    def _save_and_refresh(self, load_conversation: bool = True, scroll_to_bottom: bool = True) -> None:
        self.store.save(self.state)
        self._refresh_project_list()
        self._refresh_model_selector()
        if load_conversation:
            self._load_active_conversation(scroll_to_bottom=scroll_to_bottom)
        else:
            self._refresh_context_indicator()
        self._refresh_status()

    def _refresh_status(self, state: str = "就绪") -> None:
        project = self._active_project()
        model = self._selected_model() if self.state.models else None
        project_label = project.workspace if project else "无项目"
        model_name = model.name if model else "无模型"
        key_state = "已设置模型密钥" if model and (self.session_api_keys.get(model.id) or os.environ.get(model.env_var, "")) else "未设置模型密钥"
        attachment_state = f"附件={len(self.pending_attachments)}"
        self.statusBar().showMessage(f"{state} | {attachment_state} | 项目={project_label} | 模型={model_name} | {key_state}")


def main() -> None:
    app = QApplication(sys.argv)
    apply_dark_palette(app)
    app.setApplicationName("Lets coding")
    app.setWindowIcon(QIcon(str(resource_path("assets/app_icon.png"))))

    def show_exception(exc_type, exc_value, traceback):
        QMessageBox.critical(None, "程序异常", f"{exc_type.__name__}: {exc_value}")
        sys.__excepthook__(exc_type, exc_value, traceback)

    sys.excepthook = show_exception
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
