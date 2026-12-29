HardwareCI | 嘉立创 EDA 设计检查工作台
Windows x64 免安装版

1. 将整个 HardwareCI 文件夹解压到本机较短的目录。不要在 ZIP 内直接运行。
2. 双击 HardwareCI.cmd。浏览器没有自动打开时，访问窗口中显示的本机地址。
   请保留启动窗口；按 Ctrl+C 停止。端口 8765 被占用时会另选端口。
3. 第一次试用：使用指南 → 试用 R1 示例 → 预览 3 条规则 → 确认规则并运行。
   正常版通过 3 条，故障版通过 1 条、失败 2 条。R1 由 4.7 kΩ 变为 47 kΩ。
   这是已归档的真实原理图快照，不会重跑 EDA、不需要模型密钥，不改板。

自己的板：安装嘉立创 EDA 专业版桌面端并登录，保存工程。
选择“打开工程”，从 EDA 导入或选择 .epro2。网页版登录不能代替桌面 CLI。
找不到程序时，把环境变量 HARDWARECI_EDA_CLI 设为 lceda-pro.exe 完整路径，再启动。
EDA 重检会重新提取，设计测试则复用当前快照。未知不代表通过。

工作台直聊：本机已通过 ChatGPT 登录 Codex CLI 时，选“设计测试 → AI 对话 →
Codex · 工作台直聊”。核对发送范围，点“发送给 Codex”，可继续追问。
这会使用 Codex 额度，不需要注册 MCP。AI 给出的规则仍需你确认后才会运行。
需要附上检查摘要时勾选对应选项；默认不发送工程文件、器件数值或走线长度。

另一个入口：想从外部 Codex 会话调用 MCP，可在确定存放位置后双击 Connect-Codex.cmd。
这需要已安装 Codex CLI，并在输入 Y 后才会注册。已有同名配置不会覆盖。
手动配置其他 MCP 客户端：在此目录运行 HardwareCI.cmd --config。
环境检查：HardwareCI.cmd --check。均不会自动发送工程或调用收费模型。

工程副本、历史记录保存在当前用户的 %LOCALAPPDATA%\HardwareCI\runs。
不要分享该目录，尤其是其中的 .mcp、工程文件和快照。只在可信的本机使用。
换电脑请传原始 ZIP，不要传旧机器的工作目录。免安装包不含 EDA、Codex、账号或密钥。
桌面启动失败时，请检查是否已完整解压、路径过长、文件被拦截或目录不可读。

说明与更新：https://github.com/thisisneymar123/HardwareCI
应用许可见 LICENSE；Python 许可见 runtime\LICENSE.txt；
依赖版本见 windows-x64.lock，各自的授权文本在 runtime\Lib 中的 *.dist-info 目录。
