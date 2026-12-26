# AI 数据分析工作台

![License: MIT](https://img.shields.io/badge/License-MIT-2152e7.svg)
![Python: 3.10+](https://img.shields.io/badge/Python-3.10%2B-2152e7.svg)
![GUI: PySide6](https://img.shields.io/badge/GUI-PySide6-202220.svg)
![MCP: Ready](https://img.shields.io/badge/MCP-Ready-202220.svg)

Python + Minitab + Excel 的本地数据分析工作台。数据来自 Excel / CSV，统计计算支持 **Minitab COM** 与 **Python（pandas / scipy / statsmodels）双引擎**（未安装 Minitab 时自动无缝降级纯 Python），图表由 matplotlib 生成，每次分析自动附带 **AI 解读与建议**，结果统一落盘为「JSON + Markdown 报告 + 图表」，并可一键导出 **Word / Excel / PDF**。

桌面端采用 **「量化线场」（Quantized Line Field）** 设计风格，支持 **纸面线场（Paper Light）** 与 **暗夜线场（Night Field）** 双主题实时切换，提供「智能探索」与「经典单方法」双模式。

> **项目初衷与随记**
>
> 这个项目起初是为了搭建一套便捷、自动化的 Minitab 数据分析脚本，并计划在控制台中附带 AI 解读功能，好让不太熟悉 Minitab 操作的人也能轻松完成数据分析。
>
> 但在开发后期逐渐发现，如果执意追求像原版软件那样灵活多变的分析调整，控制台最终也会变得愈发复杂，反而脱离了最初“便捷易用”的本意。即便如此，项目中沉淀的大量 Python 脚本依然能够达到与 Minitab 相当的分析效果；至于其中的诸多弊端与实用性，就留待使用者仁者见仁、智者见智了。

---

## 界面预览

| 纸面线场 · 启动空态 | 纸面线场 · 回归分析报告 |
| :---: | :---: |
| ![纸面线场空态](docs/images/workbench_light_empty.png) | ![纸面线场分析结果](docs/images/workbench_light_analysis.png) |

| 暗夜线场（Night Field） | 单列体检 / 设置 / 多图查看器 |
| :---: | :---: |
| ![暗夜线场](docs/images/workbench_dark.png) | ![弹窗预览](docs/images/workbench_dialogs.png) |

---

## 环境要求与首次安装

| 项目 | 要求 |
| :--- | :--- |
| **Python** | 3.10 及以上（建议独立虚拟环境 `.venv`） |
| **操作系统** | Windows 10/11（Minitab COM 桥接仅限 Windows；纯 Python 模式跨平台可用） |
| **Minitab（可选）** | 已验证 Minitab 22.4。**未安装 Minitab 亦可直接使用**——默认 `auto` 模式会自动降级至内置纯 Python 统计内核 |

```powershell
# 1. 克隆仓库并进入目录
git clone https://github.com/62392/AI_Data_Analysis.git
cd AI_Data_Analysis

# 2. 创建并启用虚拟环境
python -m venv .venv

# 3. 安装核心依赖与桌面界面依赖
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-qt.txt
```

> 若仅需命令行（CLI）或 MCP Server，可只安装 `requirements.txt`。

---

## 启动方式

### 1. `start.bat` 启动（推荐，最省心）

在项目根目录直接双击 **`start.bat`**，或在 CMD 中运行：

```bat
start.bat
```

- 自动优先使用项目虚拟环境 `.venv\Scripts\python.exe`（若不存在则自动回退系统 `python` / `py`）。
- 自动设置 UTF-8 编码与无缓冲日志，弹出独立控制台实时显示操作与分析进展，并写入 `logs\workbench.log`。
- 异常退出时会保留窗口并打印退出码，便于排查问题。

### 2. Python 启动方式

```powershell
# 主入口
.\.venv\Scripts\python.exe ai_workbench.py

# 或直接运行 Qt 主模块
.\.venv\Scripts\python.exe workbench_qt.py

# 兼容入口
.\.venv\Scripts\python.exe ai_workbench_qt.py
```

强制以纯 Python 极速模式启动（完全不启动 Minitab COM）：

```powershell
$env:WORKBENCH_ENGINE_MODE = "python"
.\.venv\Scripts\python.exe workbench_qt.py
```

### 3. 终端启动方式（命令行 / Agent / 自动化）

在 PowerShell 或 CMD 中进入项目目录，既可拉起桌面界面，也可通过 `run.py` 直接运行统计分析、DOE 与报告导出：

```powershell
cd <你的项目路径>

# 在终端启动桌面界面
.\.venv\Scripts\python.exe ai_workbench.py

# 查看所有可用统计方法与参数
.\.venv\Scripts\python.exe run.py --list-methods

# 用仓库自带示例数据快速体验一条完整分析
.\.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "序号" --column "C1 数据" --method 相关性分析 --json
```

---

## 桌面工作台核心特性

- **双分析模式**：
  - **智能探索**：自动完成全表列体检（数值/分类/偏态/离群/缺失率），支持输入自然语言意图（如「温度和机台对厚度的影响，规格 9.8~10.2」）自动匹配变量与规格限，自由勾选多项推荐分析与独立探索图表一次性执行。
  - **经典单方法**：按语义角色（X/Y、响应/分组、部件/操作员/测量值）选择变量并动态生成结构化参数输入与校验。
- **数据加载与防呆**：支持拖拽或浏览 `.xlsx / .xlsm / .csv`（自动识别 UTF-8 / GBK），支持手动指定表头行号、多条件行筛选（分类列支持输入联想）、前 200 / 后 100 行切片预览，以及**末尾疑似合计/汇总行自动检测与一键排除**。
- **交互与可视化**：
  - 双击预览表列头打开 **单列体检卡片**（原生分布直方图 / 分类条形图、分位数、偏度/峰度、快捷设为 Y/X/分组）。
  - 表格支持框选复制 TSV（可直接粘贴进 Excel）。
  - 修改方法/变量/参数时采用**非破坏式过期提示横幅**，保留上一轮结果直到重跑更新。
  - 点击结果中任意图表打开 **高清图表查看器**（← / → 多图翻页、`Ctrl+滚轮` 缩放、拖拽平移、一键复制与另存 PNG）。
  - 顶部「设置」弹窗可视化配置引擎策略（`auto` / `minitab` / `python`）、LLM 解读、纸面/暗夜主题与减弱动效偏好（`QSettings` 持久化）。
- **常用快捷键**：

| 快捷键 | 功能 |
| :--- | :--- |
| `Ctrl+O` | 打开数据文件 |
| `Ctrl+Enter` | 按当前模式运行/重跑分析 |
| `Ctrl+E` | 导出 Word / Excel / PDF 报告 |
| `Ctrl+B` | 收起 / 展开左侧工作流程栏 |
| `Ctrl+,` | 打开设置弹窗 |
| `F11` / `Esc` | 进入 / 退出分析结果全屏查看 |

---

## 命令行示例（`run.py`）

```bat
:: 查看可用方法（含参数说明）
.venv\Scripts\python.exe run.py --list-methods

:: 查看工作表 / 列
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --list-sheets
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --list-columns

:: 描述性统计 / 正态性检验（auto 模式下优先 Minitab，无 Minitab 自动降级 Python）
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "C1 数据" --method 描述性统计
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "C1 数据" --method 正态性检验 --json

:: 相关性分析 / 一元与多元回归（Python 引擎）
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "序号" --column "C1 数据" --method 相关性分析
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "序号" --column "C1 数据" --method 相关性分析 --row-filter '{"column":0,"operator":">=","value":"10"}'
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "序号" --column "C1 数据" --method 回归分析 --json

:: 参数与非参数假设检验
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "C1 数据" --method "单样本 t 检验" --param popmean=20
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "序号" --column "C1 数据" --method "双样本 t 检验"
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "序号" --column "C1 数据" --method "配对 t 检验"
.venv\Scripts\python.exe run.py --file 我的数据.xlsx --sheet Sheet1 --column "响应" --column "分组" --method "单因素方差分析"
.venv\Scripts\python.exe run.py --file 我的数据.xlsx --sheet Sheet1 --column "组A" --column "组B" --method "Mann-Whitney U 检验"
.venv\Scripts\python.exe run.py --file 我的数据.xlsx --sheet Sheet1 --column "响应" --column "分组" --method "Kruskal-Wallis 检验"

:: 过程能力分析（Minitab CAPA）与控制图（Xbar-R / I-MR）
.venv\Scripts\python.exe run.py --file 我的数据.xlsx --sheet Sheet1 --column "测量值" --method "过程能力分析" --param lsl=44 --param usl=56 --param target=50 --param subgroup=5 --json
.venv\Scripts\python.exe run.py --file 我的数据.xlsx --sheet Sheet1 --column "测量值" --method "控制图（Xbar-R）" --param subgroup=5
.venv\Scripts\python.exe run.py --file 我的数据.xlsx --sheet Sheet1 --column "测量值" --method "控制图（I-MR）" --json

:: 测量系统分析（Gage R&R：长表 3 列 = 部件、操作员、测量值）
.venv\Scripts\python.exe run.py --file 我的数据.xlsx --sheet Sheet1 --column "部件" --column "操作员" --column "测量值" --method "测量系统分析（Gage R&R）"

:: 生成 DOE 试验设计 & 执行 DOE 数据分析
.venv\Scripts\python.exe run.py --doe-design --factors 3 --reps 2 --center-points 2 --randomize-base 123
.venv\Scripts\python.exe run.py --file DOE设计.xlsx --sheet DOE设计 --column A --column B --column C --column 响应 --method "DOE 试验分析" --json

:: 导出报告（--export 可重复，按需多选 docx / xlsx / pdf）
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "序号" --column "C1 数据" --method 相关性分析 --export docx --export pdf
```

CLI 默认隐藏 Minitab 窗口（`--visible` 可显示），加 `--no-interpret` 可关闭解读，加 `--json` 输出结构化 JSON。每次分析结果默认落盘至 `reports\<时间戳>\`：

```text
reports\20261226_180000\
├─ result.json                  # 结构化结果（含 metrics / tables / interpretation / exports）
├─ report.md                    # 中文报告（统计结果 + 结论 + AI 解读 + 图表引用）
├─ report.docx / .xlsx / .pdf   # 可选：通过 --export 或界面「导出报告」生成
├─ minitab_output.txt           # Minitab 原始输出（仅 Minitab 方法，可追溯）
└─ charts\                      # 分析生成的 PNG 图表
```

---

## 当前支持的 16 种统计方法

| 方法 | 默认引擎 | 需要列数 / 角色 | 主要输出 |
| :--- | :--- | :--- | :--- |
| 描述性统计 | Minitab（可降级 Python） | 1（测量值） | N/N*/均值/标准误/标准差/四分位数/极值 + 直方图/箱线/运行图 |
| 正态性检验 | Minitab（可降级 Python） | 1（待检验变量） | AD P 值（兼容 `<0.005`）+ 直方图/正态拟合/Q-Q/箱线 |
| 相关性分析 | Python（scipy） | 2（X, Y） | Pearson r/P、Spearman ρ/P + 散点与线性拟合图 |
| 回归分析 | Python（statsmodels OLS） | 2（X, Y） | 一元回归方程、R²、F/P、系数显著性 + 置信带/残差/Q-Q 图 |
| 多元线性回归 | Python（statsmodels OLS/GLM） | ≥3（2–15 自变量 + Y） | 混合数值/分类自变量（自动 Dummy 编码）、标准化 Beta、Type II 偏 F、VIF 与秩亏共线性诊断 |
| 单样本 t 检验 | Python（scipy） | 1（样本测量值） | t/P、95% CI（`popmean` 默认 0）+ 直方图与参考线 |
| 双样本 t 检验 | Python（scipy，Welch） | 2（组 A, 组 B） | 均值差、t/P、差值 CI（不假设方差齐）+ 箱线与散点图 |
| 配对 t 检验 | Python（scipy） | 2（配对前, 配对后） | 差值均值、t/P、差值 CI + 差值分布与配对连线图 |
| 单因素方差分析 | Python（scipy/statsmodels） | 2（响应, 分组） | F/P、η²、Levene 齐性检验、Tukey HSD 事后比较 + 分组箱线散点图 |
| Mann-Whitney U 检验 | Python（scipy） | 2（组 A, 组 B） | 非参数 U 统计量、P 值、秩双列相关效应量 r + 箱线散点图 |
| Kruskal-Wallis 检验 | Python（scipy） | 2（响应, 分组） | 非参数 H 统计量、P 值、效应量 ε² + 分组箱线散点图 |
| 过程能力分析 | Minitab（CAPA，可降级 Python） | 1（过程测量值） | Cp/Cpk/Pp/Ppk/Cpm/PPM（参数 `lsl`/`usl`/`target`/`subgroup`）+ 能力图 |
| 控制图（Xbar-R） | Minitab（可降级 Python） | 1（按行组成子组） | Xbar/R 中心线与控制限、8 条判异规则（参数 `subgroup`）+ 双面板控制图 |
| 控制图（I-MR） | Minitab（可降级 Python） | 1（过程测量值） | I/MR 中心线与控制限、8 条判异规则 + 双面板控制图 |
| 测量系统分析（Gage R&R） | Minitab（可降级 Python） | 3（部件, 操作员, 测量值） | %GRR、重复性/再现性、NDC + 方差分量/操作员/部件均值三联图 |
| DOE 试验分析 | Python（statsmodels OLS） | ≥3（因子 + 响应） | 效应/系数、ANOVA、曲率与失拟检验、Lenth PSE + Pareto/主效应/交互图 |

> - 超过 200,000 行的列写入 Minitab 时会流式写入临时文本文件并用 `READ` 导入，完成后自动清理。
> - 多列方法按行对齐（任一行缺值或 `±Inf` 会安全剔除）。
> - 引擎策略支持 `auto`（默认，优先 Minitab，不可用自动回退 Python）、`minitab`（严格 Minitab）、`python`（纯 Python 极速模式）。

---

## 目录结构

```text
AI_Data_Analysis/
├─ config/
│  └─ settings.py                # 路径、引擎策略、默认 α、.env 自动加载与 LLM 配置
├─ docs/
│  └─ images/                    # README 界面预览截图
├─ src/
│  ├─ methods/                   # 方法注册表与实现子包（spec / descriptive / hypothesis / regression / quality）
│  ├─ charts/                    # Matplotlib 图表子包（base / distribution / hypothesis / regression / quality）
│  ├─ export/                    # 统一 ReportModel 与 Word / Excel / PDF 导出子包
│  ├─ ui/                        # PySide6 量化线场界面子包（theme / icons / animations / widgets / dialogs / panels / result_html）
│  ├─ analysis_core.py           # 数据读取、表头识别、行筛选、汇总行检测、调度与落盘
│  ├─ mtb_bridge.py              # Minitab COM 桥接与输出解析器
│  ├─ python_bridge.py           # 纯 Python 统计降级内核
│  ├─ planner.py                 # 全表体检、自然语言意图解析、变量驱动推荐规划
│  ├─ explorer.py                # 多因子关键原因筛查与自由图表组合执行器
│  ├─ spc.py                     # 控制图 8 条判异规则（Western Electric / Minitab）
│  ├─ doe.py                     # DOE 试验设计生成（输出 Excel 运行表）
│  ├─ doe_analysis.py            # DOE 试验数据分析（编码、效应、ANOVA、曲率/失拟）
│  ├─ interpret.py               # AI 解读层（离线规则引擎 + 可选 OpenAI 兼容 LLM）
│  ├─ report.py                  # result.json 与 report.md 渲染
│  ├─ mcp_server.py              # 本地 MCP Server（stdio，向 Agent 暴露统计工具）
│  ├─ progress.py                # 任务进度与协作式取消信号
│  └─ common.py                  # 日志、时间戳、数值格式化、标签清洗
├─ tests/                        # 223 项自动化测试（含 Qt 界面、统计内核、SPC、DOE、导出、MCP）
│  ├─ fixtures/                  # 真实 Minitab 输出样本
│  ├─ check_pipeline.py          # 端到端真机检查（需 Minitab）
│  ├─ capture_fixtures.py        # 采集真实 Minitab 输出样本
│  ├─ test_qt_workbench.py       # 桌面工作台交互与量化线场规范测试
│  ├─ test_p0_kernel.py          # 统计内核鲁棒性测试
│  ├─ test_p1_cache_and_modules.py
│  ├─ test_p2_stats_and_repo.py
│  ├─ test_data_scope.py / test_progress_cancel.py / test_parsers.py
│  ├─ test_python_methods.py / test_minitab_methods.py / test_spc.py / test_msa.py
│  ├─ test_doe.py / test_doe_analysis.py / test_planner_explorer.py
│  └─ test_export.py / test_mcp_server.py / test_interpret.py
├─ start.bat                     # Windows 一键启动器（实时控制台日志）
├─ ai_workbench.py               # PySide6 桌面工作台主入口
├─ ai_workbench_qt.py            # PySide6 兼容入口
├─ workbench_qt.py               # Qt 主窗口控制器
├─ run.py                        # CLI 命令行入口
├─ mcp_server.py                 # MCP Server 入口
├─ mcp_config.example.json       # MCP 客户端配置示例
├─ requirements.txt              # 核心与 CLI / MCP / 导出依赖
├─ requirements-qt.txt           # PySide6 桌面界面依赖
├─ LICENSE                       # MIT License
├─ archive/                      # 历史 v1 版本与旧 Tkinter 界面归档（不参与运行）
├─ 分析报告.xlsx                  # 示例数据文件
└─ 项目进度总结.md               # 阶段迭代与架构复盘记录
```

---

## DOE、报告导出与 AI 解读

### DOE 设计生成与分析

```bat
:: 3 因子全因子 × 2 仿行 + 2 中心点，固定种子可复现
.venv\Scripts\python.exe run.py --doe-design --factors 3 --reps 2 --center-points 2 --randomize-base 123

:: 4 因子 8 次运行的部分因子设计（分辨度 IV）
.venv\Scripts\python.exe run.py --doe-design --factors 4 --runs 8 --json
```

输出 `doe_design.xlsx`（运行表 + 设计摘要）与 `report.md`。填入响应值后，在界面点击「DOE 分析」或通过 CLI 传入因子列与响应列即可自动编码、检验曲率/失拟并生成 Pareto、主效应与交互作用图；分辨度不足时自动退化为仅主效应，饱和设计改用 Lenth PSE 界限。

### 报告导出（Word / Excel / PDF）

- **Word（.docx）**：标题、对象/参数信息、统计结果、明细表、结论、AI 解读与原图嵌入。
- **Excel（.xlsx）**：「概览」「指标」「图表」+ 每张明细表独立 Sheet，便于二次复核计算。
- **PDF（.pdf）**：与 Word 同版式，优先嵌入系统微软雅黑（缺失时回退 `STSong-Light`），支持 `· × ≤ ≥ ± μ σ ² — … →` 等统计符号。

### AI 解读层（离线规则 + 可选 LLM）

- **默认离线规则引擎**：毫秒级、确定性、**零网络请求**，按方法类型解读核心指标、风险与建议。
- **可选 LLM 增强**：支持在界面「设置」弹窗配置，或在项目根目录 `.env` / 环境变量中配置（`.env` 会由 `config/settings.py` 自动加载，且已被 `.gitignore` 忽略，请勿提交密钥）。调用失败自动回退本地规则引擎：

```env
WORKBENCH_LLM_ENABLED=1
WORKBENCH_LLM_API_KEY=sk-...
WORKBENCH_LLM_BASE_URL=https://api.deepseek.com/v1
WORKBENCH_LLM_MODEL=deepseek-chat
```

---

## Agent 工具化（MCP）

`mcp_server.py` 是一个本地 stdio MCP Server，向 Claude Code / Claude Desktop 等支持 MCP 的客户端暴露工作台的确定性统计工具：

```powershell
claude mcp add ai-data-analysis -- <项目路径>\.venv\Scripts\python.exe <项目路径>\mcp_server.py
```

或在客户端配置中参考 `mcp_config.example.json`（请将路径替换为你的实际安装位置；若使用 LLM 增强解读，需在 server `env` 字段中传入 `WORKBENCH_LLM_*` 变量）。

暴露工具包括：`get_workbench_info`、`list_methods`、`list_sheets`、`list_columns`、`run_analysis`、`generate_doe_design`、`analyze_doe`、`read_report`、`get_result`、`export_report`、`list_recent_runs`。所有工具统一返回 `{"ok": true, ...}` 或 `{"ok": false, "error": ...}`，stdout 专用于 MCP 协议，日志输出到 stderr 与 `logs/workbench.log`。

---

## 扩展新分析方法

1. 在 `src/methods/` 对应子模块中编写 runner 函数，并通过 `METHODS["方法名"] = MethodSpec(...)` 注册（声明 `engine`、`n_columns`、`column_roles`、`column_kinds`、`params`）。
2. 如需配套新图表，在 `src/charts/` 对应子模块添加函数并自动套用线程安全包装。
3. 桌面界面、CLI 与 MCP 会自动读取 `METHODS` 注册表完成适配；如需定制专业解读，在 `src/interpret.py` 的 `_RULES` 中追加规则即可。

---

## 设计要点与坑

1. **Minitab 文本解析是“唯一可行路径”**：实测 `project.Worksheets.Item(1).Columns` 返回空集合，因此通过 `PRINT` 输出 + 正则解析，并用 `tests/fixtures/` 的真实输出做金标准回归测试。
2. **P 值可能是 `<0.005` 上界**：`parse_p_value` 保留 `is_upper_bound` 标记，按区间与 `α` 判定，避免把 `<0.005` 当作精确值。
3. **正态性检验优先采用 Minitab Anderson-Darling**：scipy 的 `anderson` 查表 P 值上限仅 0.15。
4. **四分位数口径差异**：Minitab `DESCRIBE` 使用 `n+1` 插值（对应 numpy `method="weibull"`），与 numpy 默认 `linear` 不同。
5. **退出时防止模态弹窗卡死**：Minitab 22.4 修改项目后直接退出会弹出保存确认框。`MinitabBridge.shutdown()` 会先另存到带 PID 与随机后缀的唯一临时 `.mpx` 再 `Quit`，避免文件锁定弹窗，且绝不影响用户手动打开的 Minitab 窗口。
6. **`.venv` 里的 `mtbpy` 与工作台无关**：工作台仅通过 `win32com` 走 COM 调度。
7. **能力分析 / 控制图 / Gage R&R 均通过“存储到列”读取数值**：完全绕开本地化报告文本，并由 `src/spc.py` 在 Python 侧执行 8 条判异规则。
8. **DOE 分析用 Python OLS**：显式计算编码、别名、曲率与 Lenth 界限；饱和设计残差自由度为 0 时 P 值统一显示为“—”。
9. **MCP worker 线程 COM 初始化**：`MinitabBridge` 显式配对调用 `pythoncom.CoInitialize()` / `CoUninitialize()`，确保多线程工具调用稳定。
10. **报告导出共用 `ReportModel` 与延迟导入**：Word/Excel/PDF 源自同一模型，重依赖（`python-docx` / `reportlab`）按需加载，不拖慢启动速度。

---

## 常见问题（FAQ）

- **没有安装 Minitab 能用吗？**
  可以。默认 `auto` 模式会自动降级至纯 Python 统计内核；也可直接设置 `WORKBENCH_ENGINE_MODE=python` 或在「设置」弹窗切换为纯 Python 极速模式。
- **PDF 或图表中文显示异常怎么办？**
  Windows 下默认使用微软雅黑（`msyh.ttc` / `msyhbd.ttc`）；若环境缺少该字体，PDF 会回退 `STSong-Light`，matplotlib 需在 `config/settings.py` 调整 `FONT_FAMILY`。
- **分析失败或异常中断后担心有残留 Minitab 进程？**
  工作台仅管理自身启动的 PID，退出时会主动清理；若因强杀脚本留下进程，可在任务管理器中结束对应的 `Mtb.exe`。
- **如何在不联网的环境下运行？**
  默认不启用 LLM 时，所有统计分析、图表生成、规则解读与报告导出均 **100% 本地离线运行**。

---

## 测试

```powershell
# 全部单元测试（223 项，秒级，不需要 Minitab）
$env:QT_QPA_PLATFORM="offscreen"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# 单独运行桌面界面与量化线场规范测试
.\.venv\Scripts\python.exe -m unittest tests.test_qt_workbench -v

# 端到端真机检查（需本机 Minitab，约 10–20 秒）
.\.venv\Scripts\python.exe tests\check_pipeline.py

# 重新采集真实 Minitab 输出样本（Minitab 升级后执行）
.\.venv\Scripts\python.exe tests\capture_fixtures.py
```

---

## 开源协议

本项目基于 [MIT License](LICENSE) 完全开源，欢迎自由使用、学习、修改与再分发。

## 归档说明

`archive/` 保留 v1 时期的验证脚本与旧版 Tkinter 界面（如 `ai_workbench_v1.py`），仅作历史追溯，不参与运行。
