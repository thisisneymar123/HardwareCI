# HardwareCI 交互工作台

工作台是本机网页，不是云端工程，也不是单块板的演示截图。浏览历史结果不需要重新运行 EDA。新工程检查使用本机嘉立创 EDA 专业版 CLI，在隔离副本上执行。网页不向模型服务或 GitHub 发送用户设计，不切换 EDA 模式，不创建云工程。

## 打开自己的板

在仓库根目录运行：

```powershell
python -m pip install -e .
python -m hardwareci doctor --json
python -m hardwareci ui --open
```

默认地址为 `http://127.0.0.1:8765/`。端口被占用时加 `--port 0`，或双击 [Windows 启动脚本](../scripts/open_workbench.cmd) 自动选端口。关闭浏览器标签不会中断原生检查。完成后在启动窗口按 Ctrl+C 停止服务。

1. 用已保存、已关闭的可信工程。直接拖入，或点“打开工程”。不能仅凭网页中的项目名称读取云端设计。
2. 核对工程名、哈希前缀和 PCB。多板工程可选单块，2 至 16 块可检查 PCB 也可批量逐块执行。空白 PCB 不计通过。工程文件夹中只有索引、缺少设计文件时会中止。
3. 选择“开始检查”。违规是检查结果，不是程序崩溃。检查失败保留上次结果，不能将旧记录当作新检查。
4. 左上角切换板子，也能用文件名、PCB 名或哈希搜索。右上角的记录按钮列出报告路径、客户端版本、模式、会话、命令和关闭状态。

| 输入 | 要求 |
|---|---|
| `.eprj2` | 单个已关闭的原生数据库。先在隔离副本读取 PCB 清单，随后再在独立副本执行原生检查。 |
| `.eprj3` | 选择直接含索引、`pcb/` 和关联 `sch/` 的完整工程文件夹。按文档 UUID 匹配，不按文件名猜板子。 |
| `.epro2` | 导出的原生工程包。只在客户端提供本地目录导入的 `HALF_OFFLINE` 模式下工作。`ONLINE` 时拒绝此导入，不回退到云端；改用已有 `.eprj2` 或 `.eprj3` 工程。 |

浏览器一次传一个工程至回环地址，最多 256 MiB、4096 个文件。当前不接收裸 `.epcb2`、Gerber、PDF、任意 ZIP 或 KiCad 文件。KiCad DDR3 是[独立专项](ddr3.md)。本机原生工程检查接受 `ONLINE` 和 `HALF_OFFLINE`，记录实际模式。网络、EDA 登录与桌面端自身服务按本机配置运行。

## 读懂结果

| 视图 | 依据和边界 |
|---|---|
| PCB 检查 | 原生布尔结果与分组明细的叶子条目交叉核对，独立统计飞线。按网络、器件、图元、规则查找。无坐标的全局违规保留原始记录，不虚构位置。 |
| 引脚核对 | 比较原理图、PCB 网表和实际焊盘。缺页、器件身份不一致或无唯一关联原理图时为 `UNKNOWN`。额外焊盘等未决项为 `REVIEW`。匹配引脚数量不等于已布通。 |
| 网络 | 选中走线或网络后，查看总长、走线层、过孔及可见焊盘；可选择另一网络比较。飞线和铺铜可在图层菜单切换。 |
| 高速网络 | 读取工程声明的差分对和等长组，不凭网络名猜测。比较 EDA 全网长度的最大值与最小值；成员缺失、重复、未布线或不足两个时不报有效极差。没有声明时仍可手动比较两个网络。 |
| DDR3L 路径、修复对比 | 只有满足 H618 验证条件才显示相应专项。原有审批只涵盖指定工程的 19 段 SDC 走线，不能迁移到另一块板。界面不执行写板。 |
| 回归用例 | 读取 10 组已核验的原理图记录，可以通过 CLI 重跑。正常、故障按相应设计规则定义，不代表其 PCB DRC 一定为零。 |

板图是可定位的二维视图，非制板输出。隐藏但启用的铜层也计入层数，依据 [EPCB_LayerStatus](https://prodocs.lceda.cn/cn/api/reference/pro-api.epcb_layerstatus.html)。缺失的显示几何、原生飞线总数与可画数量分开记录。图像、差分极性元数据及全网长度都不能代替阻抗、眼图、DDR 训练、时序或量产验收。

## 独立实板验收

源数据来自 [EasyEDA Viewer 样例固定提交](https://github.com/easyeda/easyeda-viewer/tree/6afb7258e8e46bd636240e8113a48a883f9488f8/samples)。下表为嘉立创 EDA 专业版 `4.1.128.eafc08c8` 的本机实测，不是预置规则的预期值。样例工程及其坐标、用户标识和原始会话文件不随代码发布。

| 工程 / 文档 | 原生 PCB 违规 | 飞线 | 引脚核对 |
|---|---:|---:|---|
| H610-eprj3 / PCB | 1,064 | 0 | 5,709 / 5,709 已连接引脚匹配，另有 26 个仅 PCB 端的引脚键，待核对 |
| ESP32S31-epro2 / PCB | 0 | 0 | 原理图仅返回 9 / 11 页，未知 |
| RA6E2-eprj3 / PCB1 | 0 | 0 | 未唯一关联原理图，未知 |
| RA6E2-eprj3 / PCB1_1 | 308 | 0 | 未唯一关联原理图，未知 |
| RA6E2-eprj3 / PCB2 | 172 | 126 | 170 / 170 已连接引脚匹配，但没有布通 |
| RA6E2-eprj3 / PCB3 | 173 | 126 | 原理图页面、网表或放置器件的身份集合不一致，未知 |

H610 主板共 6 层、34 页原理图、1,060 个器件、1,046 个网络、32,427 条直线、6,646 个过孔、156 个差分对、4 个 DDR 等长组。PCB 违规为 1,015 项间距、48 项封装内间距、1 项网表差异；原理图另有 210 个警告。两次独立检查的 DRC 明细、飞线、铜层、器件、引脚和高速网络统计一致。原始结果超过 CLI 的 8 MiB 返回上限时，经本机临时文件传递并核对长度与 SHA-256，不截断明细。

## 命令与文件

```powershell
# 注册可重检的本机工程。可重复 --project；不要把 --runs 放在源工程内。
python -m hardwareci ui --project "D:\boards\board-folder" --runs runs --open

# 单独采集可视化几何。多 PCB 工程加 --pcb <文档 UUID>。
python -m hardwareci pcb-drc --project "D:\boards\board.eprj2" --view --out runs/board-check

# 加载已完成的修复记录；参数指向含 repair.json 的目录。
python -m hardwareci ui --runs runs --repair "D:\audits\verified" --open

# 导出全部有效记录到一个新 HTML，不带运行接口，也不覆盖已有文件。
python -m hardwareci ui --runs runs --export review.html
```

导入的工程副本保存在 `runs/ui-inputs/<任务>/`，完整检查记录在 `runs/ui/<任务>/`，多板另分 `pcb-1/` 等目录。重启后可以浏览历史记录；重新检查未注册的工程时需再次选择文件，或用 `--project` 注册。以前只运行 `pcb-drc` 而未加 `--view` 的记录可能缺焊盘或板框显示，可重新检查补齐。

网页可导出当前报告 JSON、违规或高速网络 CSV、画布 PNG。自包含 HTML 会带上本机有效记录的设计几何和证据。上述目录和导出物都可能包含敏感设计信息，**不要直接提交到公共仓库**。只清理自己明确选定的本地记录，并先确保没有正在运行的任务。

## 本机界面回归

`python -m pytest` 默认只做不依赖本机 EDA 的合同测试。已有原生检查记录时，可额外用 Playwright 检查所有板子的切换、画布像素、导出、移动端和可用的高速网络视图。这个测试不会触发 EDA 写入或重检。

```powershell
python -m pip install -e ".[dev]" playwright
$env:HARDWARECI_UI_RUNS = "runs"
$env:HARDWARECI_BROWSER = "msedge"
python -m pytest tests/test_workbench_browser.py -ra
```

浏览器默认使用已安装的 Edge。要覆盖对比视图，可另设 `HARDWARECI_UI_REPAIR`，指向已有的、验证通过的 `repair.json` 所在目录。
