# Lets coding

Lets coding 是一个用 Python 和 PyQt6 编写的 Windows 桌面端编程智能体。用户选择一个工作目录后，可以在图形界面中向模型提出编程任务；应用会与 OpenAI 兼容的模型接口交互，并在本地自主读取文件、写入文件、搜索文本和执行命令，完成类似简化版 coding agent 的工作流。

本项目不封装现成 agent 产品，也不使用 LangChain、LlamaIndex、OpenAI Agents SDK、Claude Agent SDK、AutoGen、CrewAI 等 agent 框架。对话历史、上下文裁剪、工具定义、本地工具执行、模型 JSON 输出解析、循环终止和错误处理均在项目代码中自行实现。

## 主要功能

- Windows 桌面端暗色界面，应用名称为 `Lets coding`。
- 项目管理：首次启动可新建项目并选择工作目录，项目和对话会持久保存到本机应用数据目录。
- 多对话管理：同一项目下可以创建、切换、删除对话，删除前会提示确认。
- 模型管理：默认提供 `deepseek-chat` 配置，也可以添加或删除自定义 OpenAI 兼容模型。
- 密钥管理：API key 通过环境变量或本次运行内存输入提供，不会写入仓库或持久配置文件。
- 本地工具：支持列目录、读文件、写文件、追加文件、搜索文本、执行命令。
- Agent 循环：模型按 JSON 协议输出 `tool` 或 `final` 动作，程序解析后执行本地工具并继续迭代，直到得到最终答案、达到最大轮数或发生错误。
- 上下文管理：当前对话历史会被整理后带入后续请求，并在输入区显示近似上下文窗口占用。
- 附件输入：支持通过按钮、拖拽或粘贴添加文件和图片；图片会以 OpenAI 兼容多模态格式发送给支持识图的模型。
- 运行日志：任务执行时展示模型思考、工具调用、工具结果和错误信息；完成后折叠日志，只突出最终结果。
- Markdown 结果展示：最终回答支持 Markdown；代码块和 JSON 会以独立代码卡片展示，并提供复制按钮。
- 代码工作提示：如果回答过程中写入或追加了文件，最终结果区域会显示代码修改提示卡片。
- 对话导出：支持将当前对话导出为 PDF。

## 目录结构

```text
.
├── app/
│   ├── agent.py      # Agent 主循环、模型输出解析、上下文裁剪
│   ├── llm.py        # OpenAI 兼容 Chat Completions HTTP 客户端
│   ├── state.py      # 项目、模型、对话和附件状态持久化
│   ├── tools.py      # 本地文件和命令工具
│   └── ui.py         # PyQt6 桌面界面
├── assets/           # 应用图标等资源
├── tests/            # 单元测试
├── main.py           # 程序入口
├── requirements.txt  # 运行依赖
├── agent_desktop.spec
└── .env.example      # 环境变量示例，不包含真实密钥
```

## 安装方法

推荐在 Windows 上使用 Python 3.11 或 3.12。

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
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

## 运行方法

```powershell
python main.py
```

启动后：

1. 点击左侧 `新建项目`，选择一个工作目录。
2. 在底部输入任务。
3. 可通过 `+` 添加文件或图片附件。
4. 点击 `发送`，等待运行日志和最终结果。
5. 如需保存结果，可点击右上角 `导出 PDF`。

## 输入输出示例

示例任务：

```text
请查看当前项目结构，给 add.py 添加一个简单的单元测试，然后运行测试。
```

运行过程中界面会显示类似日志：

```text
[step]
第 1 轮请求模型

[model]
{"thought":"先查看项目文件。","action":"tool","tool":"list_dir","args":{"path":"."}}

[tool]
list_dir({"path":"."})

[observation]
file add.py 120 bytes
dir tests
```

最终结果可能类似：

```text
已完成。

- 新增 tests/test_add.py
- 验证通过：python -m unittest discover -s tests
```

如果模型返回代码块或 JSON，界面会将其显示为带复制按钮的代码卡片。

## 测试

```powershell
python -m unittest discover -s tests
```

这条命令会自动发现并运行 `tests` 目录中的单元测试，用于检查本地工具、Agent 流程和状态持久化等基础功能。

## 打包为 Windows 桌面程序

项目提供了 PyInstaller spec 文件。打包前先安装 PyInstaller：

```powershell
pip install pyinstaller
pyinstaller agent_desktop.spec
```

打包完成后，可在 `dist\LetsCoding\LetsCoding.exe` 找到生成的程序。

## 安全说明

- 不要把真实 API key 写入代码、README、截图或提交历史。
- `.env.example` 只提供变量名示例，不应该填写真实密钥后提交。
- 本地命令执行能力只在用户选择的工作目录内工作；执行命令前请确认工作目录可信。
- 工具执行时会从子进程环境中移除 `CODING_AGENT_API_KEY`，避免测试或命令输出中意外打印密钥。

## 许可证

本项目使用 MIT License，详见 `LICENSE`。
