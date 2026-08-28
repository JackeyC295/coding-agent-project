# Lets coding

Lets coding 是一个使用 Python 和 PyQt6 实现的 Windows 桌面端编程智能体。用户选择工作目录后，可以在图形界面中向模型提交编程任务；程序会调用 OpenAI 兼容的 Chat Completions 接口，并在本地自主读写文件、搜索文本、执行命令，完成一个简化版 coding agent 工作流。

项目不封装现成 agent 产品，也不使用 LangChain、LlamaIndex、OpenAI Agents SDK、Claude Agent SDK、AutoGen、CrewAI 等 agent 框架。对话历史与上下文管理、工具定义与本地执行、模型输出解析、循环终止条件和错误处理均在项目代码中自行实现。

## 主要功能

- Windows 桌面端暗色界面，应用名称为 `Lets coding`，支持自定义标题栏、侧边栏收起、窗口最小化/最大化/关闭。
- 项目管理：首次启动可新建项目并选择工作目录，项目和对话会持久保存到本机应用数据目录。
- 多对话管理：同一项目下可以创建、切换、删除对话，删除前会提示确认。
- 搜索：可搜索聊天内容、项目名和工作目录；点击结果后跳转到命中位置，并高亮关键字 5 秒。
- 模型管理：默认提供 `deepseek-chat` 配置，也可以在界面中添加或删除 OpenAI 兼容模型。
- 密钥管理：API key 通过环境变量或本次运行内存输入提供，不会写入仓库或持久配置文件。
- 本地工具：支持列目录、读文件、写文件、追加文件、搜索文本、执行命令。
- Agent 循环：模型按 JSON 协议输出 `tool` 或 `final` 动作，程序解析后执行本地工具并继续迭代，直到得到最终答案、达到最大轮数、用户停止或发生错误。
- 上下文管理：当前对话历史会整理后带入后续请求，并在输入区显示近似上下文窗口占用。
- 附件输入：支持通过按钮、拖拽或粘贴添加文件和图片；已发送图片会在对话中展示。
- 视觉模型支持：图片会以 OpenAI 兼容多模态格式发送给支持识图的模型；发送前会自动压缩过大的图片，降低 413 请求过大的概率。
- 运行日志：任务执行时展示模型输出、工具调用、工具结果、用量信息和错误信息；完成后折叠日志并突出最终结果。
- Markdown 结果展示：最终回答支持 Markdown；代码块和 JSON 会以独立代码卡片展示，并提供复制按钮。
- 代码工作提示：如果回答过程中写入或追加了文件，最终结果区域会显示代码修改提示卡片。
- 对话导出：支持将当前对话导出为 PDF，导出内容来自对话 markdown，并使用程序侧分页绘制。

## 目录结构

```text
.
├── app/
│   ├── agent.py      # Agent 主循环、上下文裁剪、模型 JSON 输出解析、图片压缩
│   ├── llm.py        # OpenAI 兼容 Chat Completions HTTP 客户端
│   ├── state.py      # 项目、模型、对话和附件状态持久化
│   ├── tools.py      # 本地文件和命令工具
│   └── ui.py         # PyQt6 桌面界面
├── assets/           # 应用图标资源
├── dist/LetsCoding/  # 已打包的 Windows 可运行程序
├── tests/            # 单元测试
├── main.py           # 程序入口
├── requirements.txt  # 运行依赖
├── agent_desktop.spec
├── .env.example      # 环境变量示例，不包含真实密钥
└── LICENSE
```

## 直接运行 EXE

仓库包含已打包的 Windows 桌面程序：

```text
dist\LetsCoding\LetsCoding.exe
```

运行时需要保留同目录下的 `_internal` 文件夹，不能只复制单个 exe 文件运行。

## 从源码运行

推荐使用 Python 3.11。当前开发和打包使用的是 Python 3.11.8。

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

配置 API key。下面命令只对当前 PowerShell 窗口生效：

```powershell
$env:CODING_AGENT_API_KEY="你的 API Key"
```

如果要设置为用户级环境变量，可以使用：

```powershell
setx CODING_AGENT_API_KEY "你的 API Key"
```

使用 `setx` 后需要重新打开终端或重启 IDE 才能读取到新环境变量。

默认模型配置为：

```text
CODING_AGENT_MODEL=deepseek-chat
CODING_AGENT_BASE_URL=https://api.mooerooster.cloud/v1/chat/completions
```

也可以在应用内添加模型，填写模型名称、Base URL 和环境变量名；临时 API key 只保存在当前运行内存中。

## 使用方法

1. 启动应用。
2. 点击左侧 `新建项目`，选择一个工作目录。
3. 在底部输入任务，可通过 `+` 添加文件或图片附件。
4. 点击发送按钮，等待运行日志和最终结果。
5. 可在右上角切换模型、添加模型、删除模型、导出当前对话 PDF。
6. 可通过左上角搜索按钮查找历史对话，选择结果后会跳转并高亮命中内容。

## 输入输出示例

示例任务：

```text
请在当前工作目录里新建一个 Python 命令行小工具 calculator.py，实现加减乘除四个功能。
同时新建 tests/test_calculator.py，使用 unittest 覆盖加减乘除和除零情况。
完成后运行 python -m unittest discover -s tests，并告诉我修改了哪些文件、测试结果是什么。
```

运行过程中界面会显示类似日志：

```text
[step]
第 1 轮请求模型

[model]
{"thought":"先查看工作目录结构。","action":"tool","tool":"list_dir","args":{"path":"."}}

[tool]
list_dir({"path":"."})

[observation]
file calculator.py 0 bytes
dir tests
```

最终结果可能类似：

```text
已完成。

- 新增 calculator.py
- 新增 tests/test_calculator.py
- 验证通过：python -m unittest discover -s tests
```

如果模型返回代码块或 JSON，界面会将其显示为带复制按钮的代码卡片。如果本次任务写入或追加了代码文件，最终回答下方会显示代码工作提示卡片。

## 打包

项目提供 PyInstaller spec 文件。需要打包时安装 PyInstaller 后执行：

```powershell
pip install pyinstaller
pyinstaller agent_desktop.spec
```

打包结果位于：

```text
dist\LetsCoding\LetsCoding.exe
```

## 测试

```powershell
python -m unittest discover -s tests
```

这条命令会自动发现并运行 `tests` 目录中的单元测试，用于检查本地工具、Agent JSON 解析、图片压缩和状态持久化等基础功能。

## 安全说明

- 不要把真实 API key 写入代码、README、截图、视频或提交历史。
- `.env.example` 只提供变量名示例，不应填写真实密钥后提交。
- API key 推荐使用环境变量；应用内临时 API key 只保存在当前运行内存中。
- 本地命令执行能力只应在可信工作目录中使用。
- 工具执行时会从子进程环境中移除 `CODING_AGENT_API_KEY`，避免测试或命令输出中意外打印密钥。

## 许可证

本项目使用 MIT License，详见 `LICENSE`。
