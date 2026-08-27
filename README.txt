编程智能体

项目简介
========

这是一个用 Python + PyQt6 实现的 Windows 桌面端 coding agent 原型。它通过 OpenAI 兼容的 Chat Completions API 与大语言模型交互，并在本地自行实现：

- 对话历史与上下文管理
- 本地工具定义与执行
- 模型输出 JSON 解析
- 多轮 agent 循环与终止条件
- 文件读写、目录浏览、文本搜索、命令执行
- PyQt 图形界面与后台任务线程

项目没有使用 LangChain、LlamaIndex、OpenAI Agents SDK、Claude Agent SDK、AutoGen、CrewAI 等 agent 框架，也没有依赖 API 服务端托管的代码执行或文件工具。


运行环境
========

建议使用 Python 3.10 或更高版本。

安装依赖：

    pip install -r requirements.txt

配置环境变量（示例为空，需自行填入真实值）：

    set CODING_AGENT_API_KEY=
    set CODING_AGENT_BASE_URL=
    set CODING_AGENT_MODEL=

如果使用 DeepSeek 或中转站，需要把 Base URL 和模型名换成服务商给出的 OpenAI 兼容配置，例如：

    set CODING_AGENT_API_KEY=xxxxxxx
    set CODING_AGENT_BASE_URL=https://api.deepseek.com/v1
    set CODING_AGENT_MODEL=deepseek-chat

不同中转站的地址可能不是上述示例，请以中转站文档为准。桌面界面里也可以直接填写 Base URL、Model 和 API Key；界面填写的值只在本次运行中使用，不会写入仓库。

Base URL 通常填到 /v1 即可，例如：

    https://api.deepseek.com/v1

如果误填成完整接口地址，例如：

    https://api.deepseek.com/v1/chat/completions

程序也会自动识别，不会重复追加 /chat/completions。

也可以复制 .env.example 为本地未入库配置文件并手动加载到环境变量中。本项目不会读取或提交任何真实 API key。


启动桌面应用
============

    python main.py

界面中可以选择工作目录、输入任务并启动 agent。agent 只能在选择的工作目录内读写文件；命令执行也会以该目录为工作目录。


打包 Windows exe
================

安装打包依赖：

    pip install pyinstaller

执行：

    pyinstaller agent_desktop.spec

打包结果位于 dist\CodingAgent\CodingAgent.exe。


模型输出协议
============

本项目没有使用 agent 框架，而是要求模型每轮只输出一个 JSON 对象：

    {
      "thought": "简短说明下一步",
      "action": "tool",
      "tool": "read_file",
      "args": {"path": "main.py"}
    }

或在完成时输出：

    {
      "thought": "任务已经完成",
      "action": "final",
      "answer": "给用户的最终说明"
    }

支持工具：

- list_dir: 列出目录
- read_file: 读取文本文件
- write_file: 写入文本文件
- append_file: 追加文本
- search_text: 在工作目录内搜索文本
- run_command: 执行本地命令


安全边界
========

- 文件路径会解析为绝对路径，并限制在用户选择的工作目录内。
- API key 只通过环境变量读取，不写入仓库、README.txt 或界面日志。
- 命令执行默认开启，但每个命令会展示在日志中；如需更严格控制，可在 app/agent.py 中关闭 run_command 工具或增加确认弹窗。
- 程序不会上传本地文件，除非 agent 明确把文件内容作为模型上下文发送。
