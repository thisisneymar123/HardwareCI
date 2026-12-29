# 换电脑使用 HardwareCI

先选一种启动方式，不要同时运行源码版和免安装版。它们默认使用不同的记录目录。

| 你要做什么 | 安装或准备 |
| --- | --- |
| Windows x64 先看示例、重复测试 | 只要 [HardwareCI 免安装包](https://github.com/thisisneymar123/HardwareCI/releases/download/v0.4.0/HardwareCI-v0.4.0-windows-x64.zip) 和浏览器 |
| 导入自己的板、重跑原生 DRC | 另装嘉立创 EDA 专业版桌面端，登录并保存工程，确认本机 CLI 可用 |
| 在工作台和 Codex 对话 | 本机 Codex CLI，可通过 ChatGPT 登录；无需 MCP |
| 在外部 AI 会话中提要求 | 支持标准 MCP stdio 的客户端；自动接入 Codex 还需要 Codex CLI |
| 开发、运行测试或自行构建 | Python 3.11+ 和完整源码，首次安装依赖需要联网 |

## Windows 免安装

1. 在 [GitHub Releases](https://github.com/thisisneymar123/HardwareCI/releases/tag/v0.4.0) 选 `HardwareCI-v0.4.0-windows-x64.zip`，不是页面底部的 `Source code`。可用下方命令核对校验值。
2. 右键「全部提取」，把整个 `HardwareCI` 文件夹放在固定的本机目录，例如 `D:\Tools\HardwareCI`。不要在压缩包内运行，不要只复制启动文件。
3. 双击 `HardwareCI.cmd`。浏览器未自动打开时，复制启动窗口里 `HardwareCI:` 后的完整地址。常用地址是 `http://127.0.0.1:8765/`，端口被占用时会换一个。重复启动会尝试重新打开同一记录目录的现有工作台。
4. 点「使用指南 → 试用 R1 示例」。[图解](workbench.md#第一次打开)里有完整的预期结果。关闭浏览器标签不会结束工作台。请在任务完成后回到启动窗口按 Ctrl+C 关闭。

<details>
<summary>核对下载的 ZIP（PowerShell）</summary>

在下载目录放好 ZIP 及同一版本的 [SHA-256 文件](https://github.com/thisisneymar123/HardwareCI/releases/download/v0.4.0/HardwareCI-v0.4.0-windows-x64.zip.sha256)，运行：

```powershell
$zip = "HardwareCI-v0.4.0-windows-x64.zip"
$expected = (Get-Content "$zip.sha256" -Raw).Split(" ")[0]
(Get-FileHash $zip -Algorithm SHA256).Hash -eq $expected
```

应返回 `True`。校验值不一致时不要运行，请重新从正式发布页下载。该包不是签名安装程序。

</details>

## 接入自己的工程

打开桌面版嘉立创 EDA 专业版并登录。点「打开工程 → 从嘉立创 EDA 导入」，也可直接选择导出的 `.epro2` 工程包。工作台会在本机建立副本，不要求先新建云工程。详见[支持格式与权限](workbench.md#打开自己的板)。

在解压目录打开 PowerShell，运行：

```powershell
.\HardwareCI.cmd --check
```

这个命令验证运行环境、MCP 依赖和 10 组公开案例，**只查找 EDA 可执行文件，不启动 EDA，也不代表已连接**。未找到时，把示例路径改成你电脑上的实际安装位置，在同一个窗口执行：

```powershell
$env:HARDWARECI_EDA_CLI = 'D:\lceda-pro\lceda-pro.exe'
.\HardwareCI.cmd --check
.\HardwareCI.cmd
```

如果已有工作台，等当前检查结束后先关闭旧启动窗口，否则会复用旧进程。环境变量只在该 PowerShell 会话及其子进程生效。配置了错误路径时不会自动换用另一套 EDA。

## 接入 AI（可选）

- **在工作台直接聊**：使用本机已登录的 [Codex CLI](https://developers.openai.com/codex/cli/)。若尚未登录，运行 `codex login`，选择 ChatGPT。重新打开工作台，在「设计测试 → AI 对话」里选「Codex · 工作台直聊」。无需运行 `Connect-Codex.cmd`，发送会消耗 Codex 额度。只用 API Key 登录时此通道拒绝发送。
- **从外部 Codex 会话调用 MCP**：确定文件夹位置后，双击 `Connect-Codex.cmd`。核对解释器路径，输入 `Y` 才会新增 `hardwareci` 配置。不会覆盖已有的其他同名配置。新开会话，请它「调用 hardwareci_status 检查连接」。
- **其他 MCP 客户端**：在解压目录运行 `.\HardwareCI.cmd --config`，使用输出中的 `command` 和 `args`。这是本机标准输入输出服务，不能把浏览器网址当成 MCP 地址。
- **不连接 AI**：内置规则、核对单个器件值、导入 YAML/JSON、比较版本都能在本机运行。工作台里的「复制给 AI 的提问」仅复制文字，没有向模型发送消息。

[第一条提问与确认流程](mcp.md#试一块板) · [模型直连与费用](models.md)

## 常见问题

| 现象 | 处理办法 |
| --- | --- |
| 解压后提示找不到 Python | 检查是否误下了源码包；免安装包内应有 `runtime\python.exe`。请完整解压到短路径并核对校验值。 |
| 双击后打不开、地址被拒绝 | 在该目录的 PowerShell 运行 `.\HardwareCI.cmd` 查看报错和实际端口。地址只在启动工作台的电脑上有效。 |
| 看到的是旧界面或旧检查 | 先刷新页面。更换程序版本时，等检查完成后停止旧进程再启动。修改云工程后重新导入，旧快照不会自动更新。 |
| 「原生检查未完成」 | `--check` 先确认程序位置，再检查桌面端登录、CLI 连接和版本。只有网页登录并不够。 |
| 看不到「Codex · 工作台直聊」 | 运行 `.\HardwareCI.cmd --check`。工作台查找 PATH 中的原生可执行文件或 Windows 的 Codex 桌面安装。也可将 `HARDWARECI_CODEX_CLI` 设为可信的 `codex.exe` 完整路径后重启，不使用 `.cmd` 包装脚本。 |
| 已找到 CLI，但发送失败 | 在同一用户下核对 `codex login status`、网络、额度和 CLI 版本。预览和选择通道都不验证登录；不支持只读、临时会话等参数的旧版 CLI 需要升级。 |
| 显示 MCP 已启用，但没有候选 | 接口开启不等于客户端已接入。用 `hardwareci_status` 核对返回的工作台地址；核实两端使用同一 `--runs`。 |
| 提示已有其他 hardwareci 配置 | 用 `codex mcp get hardwareci` 核对路径。保留旧项目时不要覆盖配置。迁移前确认原配置确属自己，再在客户端手动更新。 |
| 收到「证据不足」 | 查阅对应判定证据。缺页、无法对齐或没有原生检查数据时不能算通过。 |

## 记录、升级与隐私

免安装版默认存放在 `%LOCALAPPDATA%\HardwareCI\runs`，源码版默认在仓库的 `runs`。前者随当前 Windows 用户保留，解压新版不会自动清空。换电脑只分享官方 ZIP，不要分享旧的 `runs`、`.mcp`、`.env`、会话文件或导出的私人报告。

升级时先结束任务，把新版解压到独立文件夹；确认启动后再处理旧版。移动文件夹后，已注册的 MCP 绝对路径可能需要更新。卸载程序不会自动删除运行记录或客户端配置。

## 从源码运行

Windows x64 有 Python 3.11+ 时也可在完整源码目录双击 `HardwareCI.cmd`。它优先复用能加载**本目录**代码的虚拟环境，否则在 `.venv-hardwareci` 中创建环境并联网安装依赖，不改系统 Python。

手动安装也可在仓库根目录运行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[mcp]"
.\.venv\Scripts\python.exe -I -X utf8 -m hardwareci.desktop
```

在有 Python 3.11+ 的 Linux 或 macOS 环境，可尝试以下方式回放已归档案例。原生 EDA 连接和 Windows 启动脚本未在这些系统验证。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[mcp]'
.venv/bin/python -I -X utf8 -m hardwareci.desktop
```

## 构建与验证免安装包

从**已核对的干净源码**构建。构建器使用 [CPython 3.14.11](https://www.python.org/downloads/release/python-31411/) 官方 [Windows 嵌入版](https://docs.python.org/3.14/using/windows.html#the-embeddable-package)、固定 SHA-256 的 [Windows 依赖](../scripts/windows-x64.lock) 和已确认指纹的示例工程与归档。不会打包工作目录、第三方实板、个人设置或模型密钥。缓存完整后可加 `--offline`，默认不覆盖已有产物。

```powershell
python scripts/build_portable.py
python -m pip install -e ".[dev]" playwright
$env:HARDWARECI_WINDOWS_ZIP = (Resolve-Path "dist\HardwareCI-v0.4.0-windows-x64.zip").Path
python -m pytest tests/test_windows_bundle.py -ra
```

[发布包测试](../tests/test_windows_bundle.py)在 Windows、已安装 Edge 的条件下运行。它解压到中文与空格路径，使用不含系统 Python 的 PATH，独占一个端口，验证自动更换端口、重复启动、MCP stdio 连接、公开案例 02 的审批和结果。不连接私人工程，不等于在第二台物理电脑完成 EDA 验收。
