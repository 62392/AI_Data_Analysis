# AI 数据分析工作台（v2）

Python + Minitab + Excel 的本地数据分析工作台。数据来自 Excel / CSV，统计计算由
**Minitab COM** 或 **Python（pandas / scipy / statsmodels）** 执行，图表由 matplotlib 生成，
每次分析自动生成 **AI 解读与建议**，结果统一落盘为「JSON + Markdown 报告 + 图表」。
分析和 DOE 设计还可以一键导出 **Word / Excel / PDF** 报告。

桌面界面现已采用 **「量化线场」（Quantized Line Field）** 设计风格，支持纸面线场（Paper Light）与暗夜线场（Night Field）双主题切换、智能探索规划、数据预览与单列体检卡片、多图放大翻页与历史报告回看。

> **项目初衷与随记**
>
> 这个项目起初是为了搭建一套便捷、自动化的 Minitab 数据分析脚本，并计划在控制台中附带 AI 解读功能，好让不太熟悉 Minitab 操作的人也能轻松完成数据分析。
>
> 但在开发后期逐渐发现，如果执意追求像原版软件那样灵活多变的分析调整，控制台最终也会变得愈发复杂，反而脱离了最初“便捷易用”的本意。即便如此，项目中沉淀的大量 Python 脚本依然能够达到与 Minitab 相当的分析效果；至于其中的诸多弊端与实用性，就留待使用者仁者见仁、智者见智了。

> **开源声明**：本项目采用 [MIT License](LICENSE) 完全开源，仓库已公开，欢迎自由使用、修改与分发。

---

## 启动方式

### 1. `start.bat` 启动（推荐，最省心）

在项目根目录直接双击 **`start.bat`**（或在终端中执行）：

```bat
start.bat
```

- 自动检测并使用项目虚拟环境 `.venv\Scripts\python.exe`（若不存在则自动回退系统 `python` / `py`）。
- 自动设置 UTF-8 编码与无缓冲日志输出，打开独立控制台实时显示运行进度，并在 `logs\workbench.log` 留存日志。
- 异常退出时会保留窗口并显示退出码，方便排查问题。

### 2. Python 启动方式

确保已在虚拟环境安装依赖：

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-qt.txt
```

直接用 Python 运行工作台入口：

```powershell
# 主入口
.venv\Scripts\python.exe ai_workbench.py

# 或直接运行 Qt 主模块
.venv\Scripts\python.exe workbench_qt.py

# 兼容入口
.venv\Scripts\python.exe ai_workbench_qt.py
```

如需以纯 Python 模式启动（完全不触发 Minitab COM）：

```powershell
$env:WORKBENCH_ENGINE_MODE = "python"
.venv\Scripts\python.exe workbench_qt.py
```

### 3. 终端启动方式（命令行 / Agent / 自动化）

打开 PowerShell 或 CMD，进入项目目录后即可启动界面或直接通过 `run.py` 执行各类分析任务：

```powershell
cd C:\AI_Data_Analysis

# 在终端启动桌面界面
.\.venv\Scripts\python.exe ai_workbench.py

# 查看所有可用统计方法与参数
.\.venv\Scripts\python.exe run.py --list-methods

# 在终端直接执行分析并输出 JSON / 导出报告
.\.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "序号" --column "C1 数据" --method 相关性分析 --json
```

> 更多 `run.py` 命令行参数示例见下方「快速开始 → 2. 命令行（Agent / 自动化用）」。

---

## 目录结构

```
C:\AI_Data_Analysis\
├─ config\
│  └─ settings.py          # 路径、Minitab ProgID、默认 α 等
├─ src\
│  ├─ mtb_bridge.py        # 唯一直接调用 Minitab COM 的模块（含 P 值/描述统计解析器）
│  ├─ methods.py           # 方法注册表：描述统计、正态性、相关性、回归、t 检验、ANOVA、能力、SPC、MSA
│  ├─ analysis_core.py     # Excel/CSV 读取、列解析（多列按行对齐）、调度、结果落盘
│  ├─ planner.py           # 全表数据体检、自然语言意图解析、变量驱动智能推荐规划
│  ├─ explorer.py          # 多因子关键原因筛查、自由组合图表与多步方案执行器
│  ├─ spc.py               # 控制图 8 条判异规则（Western Electric / Minitab 检验）
│  ├─ charts.py            # 直方图/箱线/运行图/Q-Q/散点/回归/能力/控制图（中文字体已配置）
│  ├─ report.py            # result.json + report.md 渲染
│  ├─ interpret.py         # AI 解读层：本地规则引擎 + 可选 LLM 增强
│  ├─ doe.py               # DOE 试验设计生成（Minitab FFDESIGN，输出 Excel 运行表）
│  ├─ doe_analysis.py      # DOE 数据分析（效应/ANOVA/曲率/失拟 + Pareto/主效应/交互图）
│  ├─ export.py            # Word / Excel / PDF 报告导出（统一 ReportModel）
│  ├─ mcp_server.py        # 本地 MCP server：把分析/DOE/报告能力暴露给 Agent
│  └─ common.py            # 日志、时间戳、数值格式化
├─ tests\
│  ├─ test_parsers.py      # 解析器金标准测试（不依赖 Minitab）
│  ├─ test_python_methods.py  # 相关性/回归/t 检验/ANOVA（不依赖 Minitab）
│  ├─ test_minitab_methods.py # 能力/控制图 runner（fixture 假桥接）
│  ├─ test_spc.py          # 8 条控制图判异规则测试
│  ├─ test_msa.py          # Gage R&R runner 测试（fixture 假桥接）
│  ├─ test_doe.py          # DOE 设计生成测试（fixture 假桥接）
│  ├─ test_doe_analysis.py # DOE 数据分析测试（合成数据，不依赖 Minitab）
│  ├─ test_export.py       # 报告导出测试（docx/xlsx/pdf 内容与图片）
│  ├─ test_mcp_server.py   # MCP 工具函数 + stdio 协议往返测试
│  ├─ test_interpret.py    # AI 解读层测试（不调用 LLM）
│  ├─ test_planner_explorer.py # 数据体检、智能规划、多因子筛查与多步方案测试
│  ├─ check_pipeline.py    # 端到端真机检查（需 Minitab）
│  ├─ capture_fixtures.py  # 从真实 Minitab 采集测试样本
│  └─ fixtures\            # 真实 Minitab 输出样本
├─ ai_workbench.py         # PySide6 桌面工作台主入口
├─ ai_workbench_qt.py      # PySide6 兼容入口
├─ workbench_qt.py         # Qt 界面与交互层（含历史报告回看）
├─ requirements.txt        # 核心依赖清单
├─ requirements-qt.txt     # Qt 桌面界面依赖
├─ run.py                  # 命令行入口（供 Agent / 自动化调用）
├─ mcp_server.py           # MCP server 入口（stdio，供 Claude Code / Desktop 拉起）
├─ mcp_config.example.json # MCP 客户端配置示例
├─ archive\                # 历史版本与旧 Tkinter 界面归档（不参与运行）
├─ input\ output\ reports\ logs\
└─ 分析报告.xlsx            # 历史示例数据（10 个数值）
```

---

## 快速开始

### 1. 桌面界面（人用）

```bat
cd C:\AI_Data_Analysis
.venv\Scripts\python.exe ai_workbench.py
```

如当前虚拟环境尚未安装依赖：

```bat
.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-qt.txt
```

主界面使用 PySide6，支持 Excel（`.xlsx/.xlsm`）与 CSV（`.csv`，自动识别 UTF-8/GBK）文件后台异步读取。左侧步骤条可以点击跳转；进度只记录实际完成的配置/分析步骤，单纯浏览步骤不会虚增完成度。文件加载、分析、DOE 设计和报告导出均在后台执行并显示任务状态，运行期间分析设置暂时锁定。修改分析方法、变量或参数后，旧分析结果会自动清除；运行按钮会根据数据和设置校验状态启用，并提示需要补齐的内容。顶部可浏览文件、生成 DOE 设计、进入 DOE 数据分析或打开「历史报告」回看/二次导出过往结果。
流程：浏览文件 → 选工作表 →（可选）筛选数据行 → 选分析方法与变量角色 → 开始分析。
「筛选数据范围」支持多个 AND 条件（等于/不等于/包含/比较/空值），可预览命中行数；预览表、分析样本和报告都会使用并记录这个范围。切换工作表或文件会清除筛选条件。
列选择标签会随分析方法切换为 X/Y、响应/分组、部件/操作员/测量值等语义角色，并在下拉框中标注「数值，N 行」或「分类，K 类」自动匹配对应列。
带参数的方法（如过程能力分析的 LSL/USL、单样本 t 检验的 μ0）会动态生成结构化参数输入框并做实时校验。
完成后结果区直接内嵌展示指标表、详细结果表（如 Tukey HSD / DOE 效应与 ANOVA 表）、结论、AI 解读与分析图表；点「打开报告目录」可看原文件，点「导出报告」可一键导出 Word / Excel / PDF（可多选）。
主入口为 `.venv\Scripts\python.exe ai_workbench.py`；`ai_workbench_qt.py` 保留为兼容入口；旧版 Tkinter 界面已归档到 `archive/`。

### 2. 命令行（Agent / 自动化用）

```bat
:: 查看可用方法（含参数说明）
.venv\Scripts\python.exe run.py --list-methods

:: 查看工作表 / 列
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --list-sheets
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --list-columns

:: 描述性统计 / 正态性检验（Minitab 引擎，各约 6–12 秒）
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "C1 数据" --method 描述性统计
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "C1 数据" --method 正态性检验 --json

:: 相关性分析 / 回归分析（Python 引擎，通常 1–2 秒，不启动 Minitab）
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "序号" --column "C1 数据" --method 相关性分析
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "序号" --column "C1 数据" --method 相关性分析 --row-filter '{"column":0,"operator":">=","value":"10"}'
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "序号" --column "C1 数据" --method 回归分析 --json

:: 假设检验（--param 传方法参数，如单样本 μ0）
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "C1 数据" --method "单样本 t 检验" --param popmean=20
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "序号" --column "C1 数据" --method "双样本 t 检验"
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "序号" --column "C1 数据" --method "配对 t 检验"

:: 单因素方差分析（长表：第 1 列数值响应，第 2 列分组/文本）
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "响应" --column "分组" --method "单因素方差分析"

:: 过程能力分析（Minitab CAPA：规格限/目标值/子组大小用参数传入）
.venv\Scripts\python.exe run.py --file 我的数据.xlsx --sheet Sheet1 --column "测量值" --method "过程能力分析" --param lsl=44 --param usl=56 --param target=50
.venv\Scripts\python.exe run.py --file 我的数据.xlsx --sheet Sheet1 --column "测量值" --method "过程能力分析" --param lsl=44 --param usl=56 --param subgroup=5 --json

:: 控制图（Minitab XRCHART / IMRCHART）
.venv\Scripts\python.exe run.py --file 我的数据.xlsx --sheet Sheet1 --column "测量值" --method "控制图（Xbar-R）" --param subgroup=5
.venv\Scripts\python.exe run.py --file 我的数据.xlsx --sheet Sheet1 --column "测量值" --method "控制图（I-MR）" --json

:: 测量系统分析（Gage R&R：长表 3 列 = 部件、操作员、测量值）
.venv\Scripts\python.exe run.py --file 我的数据.xlsx --sheet Sheet1 --column "部件" --column "操作员" --column "测量值" --method "测量系统分析（Gage R&R）"

:: 生成 DOE 试验设计（2 水平全因子/部分因子；不读取 Excel）
.venv\Scripts\python.exe run.py --doe-design --factors 3 --reps 2 --center-points 2 --randomize-base 123

:: DOE 数据分析（因子列在前、响应列最后；自动识别编码因子）
.venv\Scripts\python.exe run.py --file DOE设计.xlsx --sheet DOE设计 --column A --column B --column C --column 响应 --method "DOE 试验分析"
.venv\Scripts\python.exe run.py --file DOE设计.xlsx --sheet DOE设计 --column A --column B --column C --column 响应 --method "DOE 试验分析" --json

:: 分析或 DOE 设计完成后导出报告（--export 可重复，按需选格式）
.venv\Scripts\python.exe run.py --file 分析报告.xlsx --sheet 原始数据 --column "序号" --column "C1 数据" --method 相关性分析 --export docx --export pdf
.venv\Scripts\python.exe run.py --doe-design --factors 3 --reps 2 --center-points 2 --export xlsx --export pdf
```

CLI 默认隐藏 Minitab 窗口（`--visible` 可显示）。Minitab 方法每次分析会启动并结束一个
独立实例（约 6–12 秒），分析完成后自动清理，不会残留后台进程。每次分析都会生成
**AI 解读与建议**（默认本地规则引擎；配置后可启用 LLM 增强，见下文「AI 解读层」），
并落盘到：

```
reports\20261212_230500\
├─ result.json          # 结构化结果（Agent 直接消费，含 interpretation / exports）
├─ report.md            # 中文报告（统计结果 + 结论 + AI 解读 + 图表引用）
├─ report.docx / .xlsx / .pdf  # 可选：用 --export 或 GUI「导出报告」生成
├─ minitab_output.txt   # Minitab 原始输出（仅 Minitab 方法；可追溯）
└─ charts\
   ├─ describe.png / normality.png / correlation.png / regression.png
   ├─ one_sample_t.png / two_sample_t.png / paired_t.png / anova.png
   ├─ capability.png / xbar_r.png / imr.png / gage_rr.png
   └─ ...
```

---

## 当前支持的方法

| 方法 | 引擎 | 需要列数 | 主要输出 |
|---|---|---|---|
| 描述性统计 | Minitab（DESCRIBE） | 1 | N/N*/均值/标准误/标准差/四分位数/极值 + 直方图/箱线/运行图 |
| 正态性检验 | Minitab（Anderson-Darling） | 1 | AD P 值（兼容 `<0.005`）+ 直方图/正态拟合/Q-Q/箱线 |
| 相关性分析 | Python（scipy） | 2（X, Y） | Pearson r/P、Spearman ρ/P + 散点+拟合图 |
| 回归分析 | Python（statsmodels OLS） | 2（X, Y） | 回归方程、R²、F/P、系数与显著性 + 拟合/残差/Q-Q |
| 单样本 t 检验 | Python（scipy） | 1 | t/P、95% CI（μ0 默认 0，参数 `popmean`）+ 直方图 |
| 双样本 t 检验 | Python（scipy，Welch） | 2（两组） | 均值差、t/P、差值 CI + 箱线+散点 |
| 配对 t 检验 | Python（scipy） | 2（前/后） | 差值均值、t/P、差值 CI + 差值分布/配对连线 |
| 单因素方差分析 | Python（scipy） | 2（响应 + 分组） | F/P、效应量 η² + 分组箱线+散点 |
| 过程能力分析 | Minitab（CAPA） | 1 | Cp/Cpk/Pp/Ppk/Cpm/PPM + 分布/规格限/能力指数图 |
| 控制图（Xbar-R） | Minitab（XRCHART） | 1 | Xbar/R 中心线与控制限、8 条判异规则 + 双面板控制图 |
| 控制图（I-MR） | Minitab（IMRCHART） | 1 | I/MR 中心线与控制限、8 条判异规则 + 双面板控制图 |
| 测量系统分析（Gage R&R） | Minitab（GAGERR） | 3（部件、操作员、测量值） | %GRR、重复性/再现性、NDC + 方差分量/操作员/部件均值三联图 |
| DOE 试验分析 | Python（statsmodels OLS） | ≥3（2 个以上因子 + 响应） | 效应/系数、ANOVA、曲率与失拟检验、R² + Pareto/主效应/交互作用图 |

Minitab 方法写入数据时，短列通过 `SET` 命令传入；超过 200,000 行的列会流式写入临时文本文件，再由 Minitab `READ` 导入，避免额外复制整列到 Python 列表，命令结束后会清理临时文件。Excel 工作表当前仍整体读入内存。

多列方法会**按行对齐**：任一行缺值则整行剔除（与 Minitab 处理缺失值的方式一致）。
带参数的方法在 CLI 用 `--param key=value`，GUI 在"参数"输入框中填 `key=value`。
过程能力分析用 `lsl`/`usl`/`target`/`subgroup` 参数；Xbar-R 用 `subgroup` 参数。

---

## DOE：设计生成与数据分析

### 设计生成

GUI 顶部「生成 DOE 设计」按钮，或 CLI：

```bat
:: 3 因子全因子 × 2 仿行 + 2 中心点，随机化（种子 123 可复现）
.venv\Scripts\python.exe run.py --doe-design --factors 3 --reps 2 --center-points 2 --randomize-base 123

:: 4 因子 8 次运行的部分因子设计（分辨度 IV）
.venv\Scripts\python.exe run.py --doe-design --factors 4 --runs 8 --json
```

输出到 `reports/<时间戳>/`：

- `doe_design.xlsx`：`DOE设计` Sheet（标准序 / 运行序 / 中心点 / 区组 / 因子列 + 空白响应列，
  可直接打印后采集数据）；`设计摘要` Sheet
- `report.md`：设计摘要、因子与编码水平、运行表、使用说明
- `minitab_output.txt`：Minitab 原始输出（设计摘要 / 别名结构，可追溯）

说明：因子水平默认 -1/+1 编码，可在 Excel 中补实际参数值；`--no-randomize` 保留标准序；
`--fraction` 选择部分因子的具体分数。

### 数据分析

采集数据后，GUI 顶部「DOE 数据分析」按钮（或在方法下拉框选择「DOE 试验分析」）打开
对话框：选响应列、勾选因子列（编码因子会自动预选），也可直接走 CLI：

```bat
:: 因子列在前、响应列最后；至少 2 个因子 + 1 个响应
.venv\Scripts\python.exe run.py --file DOE设计.xlsx --sheet DOE设计 --column A --column B --column C --column 响应 --method "DOE 试验分析"
```

输入与模型约定：

- 因子列在前、响应列最后；因子可以是 ±1/0 编码值，也可以是两水平原始值（如 20/40）。
  三水平必须是等间距的中心点设计，分析前自动编码为 -1/0/+1，报告中保留原始水平。
- 默认拟合主效应 + 二阶交互；设计分辨度不足（交互项不能同时估计）时自动退化为
  仅主效应，并在报告中说明，避免把别名结构误当成可解释的交互作用。
- 有中心点时把中心点指示变量作为曲率项纳入模型，曲率检验的误差项是纯误差；
  有仿行时输出纯误差与失拟检验。
- 无残差自由度（饱和设计）时，Pareto 图改用 Lenth PSE 误差界限，P 值显示为“—”。
- 输出效应/系数表、ANOVA 表（Type II）、因子编码表、失拟表，并生成 Pareto、
  主效应、交互作用三张图；结论和 AI 解读会指出显著项、曲率与失拟风险。

---

## 报告导出（Word / Excel / PDF）

每次分析或 DOE 设计完成后，可把同一份结果导出为三种格式：

| 格式 | 内容组织 | 适用场景 |
|---|---|---|
| Word（.docx） | 标题、分析对象/设计信息、统计结果/设计摘要、详细表格、结论、AI 解读、图表 | 编辑、会签、补充说明 |
| Excel（.xlsx） | 「概览」「指标」「图表」+ 每张明细表一个 Sheet；原始输出单独一个 Sheet | 数据复核、二次计算 |
| PDF（.pdf） | 与 Word 同版式，自动嵌入中文字体，带页码 | 归档、打印、对外发送 |

三种入口：

- **GUI**：结果出现后点「导出报告」，勾选格式；
- **CLI**：`--export docx --export xlsx --export pdf`（可重复，可只选一种）；
- **MCP**：`export_report(run_dir, formats=["docx", "xlsx", "pdf"])`。

文件写到该次报告的目录：`report.docx` / `report.xlsx` / `report.pdf`，并把路径回写到
`result.json` 的 `exports` 字段。导出内容与 `report.md` 一致，图表按原图嵌入（不重新计算）。

依赖与字体：

```powershell
.venv\Scripts\python.exe -m pip install python-docx reportlab
```

`openpyxl` / `Pillow` 已用于 Excel 读写和图表，无需额外安装。PDF 优先嵌入系统微软雅黑
（`C:\Windows\Fonts\msyh.ttc` / `msyhbd.ttc`），不可用时回退 reportlab 内置
`STSong-Light`；`· × ≤ ≥ ± μ σ ² — … →` 等符号已实测可显示。python-docx / reportlab
只在导出时导入，不影响普通分析和 MCP 启动速度。

---

## AI 解读层

每次分析都会在 `result.json` 和 `report.md` 里生成 `interpretation`，包含
`summary / highlights / advice`（LLM 启用时还有 `llm_text`）：

- **默认：本地规则引擎**（离线、确定、毫秒级）。按方法类型解释关键指标、指出风险、
  给出建议。例如：能力不足时提示"先查特殊原因再降变异"；相关分析提醒"相关不等于因果"；
  正态性被拒时建议变换或非参数方法；控制图超限时提示按 5M1E 排查。
- **可选：LLM 增强**。配置环境变量后，把「方法 + 参数 + 指标 + 结论」的 JSON 发给
  OpenAI 兼容接口，生成更自然的解读；调用失败自动回退本地规则，不影响分析主流程。
  未配置时**不会发起任何网络请求**。

PowerShell 配置示例（当前窗口生效；写入用户环境变量可用 `setx`）：

```powershell
$env:WORKBENCH_LLM_ENABLED  = "1"
$env:WORKBENCH_LLM_API_KEY  = "sk-..."          # 也可用 DEEPSEEK_API_KEY
$env:WORKBENCH_LLM_BASE_URL = "https://api.deepseek.com/v1"
$env:WORKBENCH_LLM_MODEL    = "deepseek-chat"
```

报告里的效果（节选）：

```markdown
## AI 解读与建议

过程能力：Cp = 1.01474，Cpk = 0.999521，Pp = 0.97693，Ppk = 0.962279。过程能力不足（Cpk < 1.00）。

**关键要点**
- 能力等级：过程能力不足（Cpk < 1.00）
- 预期不良率约 10000 PPM（约 1.00%）
- Cpm = 0.980895（考虑与目标值偏离）

**建议**
- 能力不足时先查特殊原因（用控制图确认过程是否受控），再降低普通原因变异。
- 若 Cp 与 Cpk 差距大，优先把过程均值调整到规格中心；若 Cp 本身偏低，需要降低变异。

*解读来源：本地规则引擎（离线）。*
```

CLI 加 `--no-interpret` 可关闭解读；`--json` 输出会包含 `interpretation` 字段。

---

## Agent 工具化（MCP）

`mcp_server.py` 是一个本地 stdio MCP server，把工作台能力暴露给 Agent，实现
“自然语言 → 选方法 → 分析 → 解读 → 报告”的闭环。服务端不调用 LLM：
自然语言理解由客户端 Agent 完成，服务端只提供确定性的统计工具。

### 安装与连接

```powershell
# 只需一次（mcp 2.x）
.venv\Scripts\python.exe -m pip install "mcp>=2.3"
```

Claude Code（在项目根目录执行，重启会话后用 `/mcp` 查看状态）：

```powershell
claude mcp add ai-data-analysis -- C:\AI_Data_Analysis\.venv\Scripts\python.exe C:\AI_Data_Analysis\mcp_server.py
```

本项目根目录已经提供 `.mcp.json`（服务器名 `ai-data-analysis`），并在
`~/.claude.json` 的项目 `enabledMcpjsonServers` 中预启用；Claude Code 打开本项目后
会读取它，重启 Code 会话即可在 MCP 列表中看到。如果客户端提示信任/启用，选择允许。
修改 Python 解释器或项目路径后，请同步更新 `.mcp.json`。

Claude Desktop：把 `mcp_config.example.json` 的内容合并到 `claude_desktop_config.json`，
重启客户端。

> 若启用 LLM 解读增强，请把 `WORKBENCH_LLM_*` 环境变量配置在 MCP 客户端的
> server `env` 里（服务进程不会自动继承你当前终端的环境变量）。

### 工具

| 工具 | 作用 |
|---|---|
| `get_workbench_info` | 版本、路径、方法数量与运行约定 |
| `list_methods` | 方法、引擎、列数要求、参数与默认值 |
| `list_sheets` / `list_columns` | 查看 Excel 工作表和列 |
| `run_analysis` | 执行任意分析方法，返回 metrics/conclusion/tables/charts/interpretation 和报告路径 |
| `generate_doe_design` | 生成 DOE 设计 Excel |
| `analyze_doe` | DOE 分析（因子 + 响应） |
| `read_report` / `get_result` | 读取 Markdown 报告 / result.json |
| `export_report` | 导出 Word / Excel / PDF，返回文件路径 |
| `list_recent_runs` | 最近的分析目录 |

所有工具返回 JSON：成功 `{"ok": true, ...}`，失败 `{"ok": false, "error": ...}`。
服务端 stdout 专用于 MCP 协议，日志写 `logs/workbench.log` 和 stderr。

### 典型对话

> 用户：分析 `实验数据.xlsx` 的「原始数据」表，X 和 Y 是否相关？

Agent 的调用顺序通常是：
`list_sheets` → `list_columns` → `run_analysis(method="相关性分析")` →
根据 `interpretation` 用中文回答；需要完整报告时再调用 `read_report`。

DOE 场景：`generate_doe_design` → 填响应 → `analyze_doe`。
服务端还注册了一个 MCP prompt「自然语言数据分析」，可直接把问题、文件和工作表
交给 Agent 规划。

---

## 扩展新分析方法

只需两步（以「卡方拟合优度检验」为例）：

**1. 在 `src/methods.py` 写 runner 并注册：**

```python
from .common import fmt_num

def run_chi_square_gof(bridge, columns, ctx):
    name, observed = next(iter(columns.items()))
    from scipy import stats
    alpha = float(ctx.get("alpha", 0.05))
    result = stats.chisquare(observed)          # 默认检验均匀分布
    return {
        "metrics": {
            "样本量 N": int(observed.size),
            "卡方值": round(float(result.statistic), 6),
            "P 值": float(result.pvalue),
        },
        "conclusion": (
            f"{name} 的卡方拟合优度检验：χ² = {fmt_num(result.statistic)}，"
            f"P = {fmt_num(result.pvalue)}（α={alpha}）。"
        ),
        "charts": [],       # 需要图就调用 src/charts.py 里的函数
        "raw": "",
    }

METHODS["卡方拟合优度检验"] = MethodSpec(
    label="卡方拟合优度检验", engine="python", n_columns=1,
    runner=run_chi_square_gof, description="Python 卡方拟合优度检验。",
)
```

**2. 需要 Minitab 的方法**把 `engine="minitab"`，并在 `src/mtb_bridge.py` 里加一个
类似 `describe()` / `normality()` 的封装（用已验证的 `ExecuteCommand` + `Outputs`）。

GUI 的方法下拉框、数据列启用逻辑、参数输入框和 CLI 的 `--method` / `--param`
会自动适配新方法（`n_columns` 决定需要选几列，`params` 声明参数，
`column_kinds=("numeric", "category")` 可声明分类分组列），无需改界面代码。

需要**可变列数**的方法（如 DOE 分析）把 `n_columns=None`，并用 `min_columns` /
`max_columns` 声明范围；CLI 继续重复传 `--column`，GUI 会禁用主界面的列下拉并
改用专用对话框选列。

新方法会自动获得一段通用解读（`src/interpret.py` 的 `_generic_rule`）；
想要更专业的解读，在 `_RULES` 里加一个规则函数即可。

---

## 设计要点与坑

1. **Minitab 文本解析是"唯一可行路径"。**
   实测 `project.Worksheets.Item(1).Columns` 返回空集合，无法直接读单元格；
   `PRINT` 输出 + 正则解析是当前稳定的做法。解析器集中在 `mtb_bridge.py`，
   并用 `tests/fixtures/` 的真实输出做金标准测试，防止 Minitab 升级/换语言后悄悄失效。

2. **P 值可能是 `<0.005` 这种上界。**
   `parse_p_value` 会保留 `is_upper_bound` 标记，结论逻辑按区间处理：
   `α=0.05` 时 `<0.005` 可以拒绝；但 `α=0.001` 时不能把 0.005 当成精确值比较。

3. **正态性检验以 Minitab 的 Anderson-Darling 为准。**
   scipy 的 `anderson` P 值是查表插值，**上限只有 0.15**，不能当真实 P 值用。

4. **Minitab 四分位数口径与 numpy 默认不同。**
   `DESCRIBE` 对 10 个数据给出 Q1=17.25（n+1 插值法），numpy 默认 `linear` 是 18.5。
   如需 Python 复现，用 `np.percentile(values, 25, method="weibull")`。

5. **退出时不能弹保存提示（重要）。**
   实测 Minitab 22.4：项目被修改后直接退出会弹"是否保存项目"的模态框，
   窗口隐藏时看不见，表现为 COM 调用/Python 退出"卡死"。
   因此 `MinitabBridge.shutdown()` 会先 `Project.SaveAs()` 到
   `logs/minitab_auto_<pid>_<随机>.mpx`（每次唯一，避免上一实例锁文件导致
   "文件已锁定"弹窗；旧文件在下次启动时清理），再 `Quit`；
   入口脚本另用 `os._exit` 兜底。用户手动打开的 Minitab 不会被保存/关闭
   （`_spawned_pids` 为空时跳过）。

6. **`.venv` 里的 `mtbpy` 与工作台无关。**
   `mtbpy` 只用于 Minitab 内嵌 Python；工作台只用 `win32com` 走 COM。

7. **能力分析 / 控制图通过"存储到列"读取结果。**
   `CAPA` 必须带子组大小参数（`CAPA C1 1;`），否则 Minitab 报"变元太少"；
   结果用 `CP/CPK/PP/PPK/CPM/PPMT/SDT/SDO` 存储子命令写入 C10-C18，
   控制图用 `CENLINE/CONLIMITS/PPOINTS` 写入 C20-C27，再 `PRINT` 解析数值表，
   完全绕开中文本地化报告文本，稳定性远高于正则解析。
   控制图的 8 条判异规则（Western Electric / Minitab 检验 1–8）由 `src/spc.py`
   在 Python 侧根据 σ 区域检测，规则可能重叠；报告和 AI 解读会列出触发规则与点号。

8. **自动另存项目必须用唯一文件名。**
   固定文件名会被上一个还没退出的 Minitab 实例锁定，`SaveAs` 会弹"文件已锁定"
   对话框并卡住。现在每次用 `logs/minitab_auto_<pid>_<随机>.mpx`，旧文件下次启动清理。

9. **Gage R&R 结果按固定行序读取。**
   `GAGERR` 用 `SVARCOMP/SSTDEV/SSTUDYVAR/SDISTINCT` 存储到 C10-C15，
   行顺序与 Minitab 方差分量表一致（合计量具 R&R、重复性、再现性、操作员、
   部件间、合计变异），最后一行 `SDISTINCT` 只有第一行有值（可区分类别数）。
   交互作用是否从 ANOVA 表中移除由 Minitab 自动判断，不影响方差分量结果。

10. **DOE 分析用 Python OLS，而不是解析 Minitab 的 FFACTORIAL 报告。**
    因子编码、别名结构、曲率项和 Lenth 界限都在 Python 侧显式计算，可单元测试、
    秒级完成；ANOVA 使用 statsmodels 的公式接口（0.15 的 `anova_lm` 只接受公式模型）。
    饱和设计（残差自由度为 0）下 bse/p 值必然是 NaN，属于预期行为，P 值统一显示为“—”。

11. **MCP 工具在 worker 线程执行，Minitab COM 必须显式初始化。**
    MCP 2.x 会把同步工具放到线程池里运行；win32com 的 `Dispatch` 在该线程会报
    “尚未调用 CoInitialize”。`MinitabBridge.__init__` 因此显式调用
    `pythoncom.CoInitialize()`，`shutdown()` 在 `finally` 中配对
    `CoUninitialize()`，CLI 和 MCP 两种调用方式都能正常工作。
    MCP server 的 stdout 专用于协议，日志只能走 stderr / 文件。

12. **报告导出共用 `ReportModel`，重依赖延迟导入。**
    三种格式从同一个模型取数，避免 Word/Excel/PDF 内容漂移；python-docx / reportlab
    只在导出函数内部导入，普通分析与 MCP 启动不必加载。PDF 优先嵌入系统微软雅黑，
    缺失时回退 `STSong-Light`，保证中文和常用统计符号可显示；Excel 的每张表单独一个
    Sheet，图表嵌入「图表」Sheet，便于复核。

---

## 测试

```bat
:: 全部单元测试（223 项，秒级，不需要 Minitab；含 Qt 工作台交互、数据筛选、SPC 判异、MSA、DOE、报告导出、MCP、AI 解读与量化线场规范）
.venv\Scripts\python.exe -m unittest discover -s tests -v

:: 端到端真机检查（会启动 Minitab，约 10–20 秒）
.venv\Scripts\python.exe tests\check_pipeline.py

:: 重新采集真实输出样本（Minitab 升级后跑一次）
.venv\Scripts\python.exe tests\capture_fixtures.py

:: Qt 主工作台交互测试（已包含在上面的 unittest 套件中）
.venv\Scripts\python.exe -m unittest tests.test_qt_workbench -v
```

---

## 开源协议

本项目基于 [MIT License](LICENSE) 完全开源，可自由使用、学习、修改与再分发。

---

## 归档说明

`archive/` 里保留 v1 时代的验证脚本和旧版 GUI（`ai_workbench_v1.py`，含正态性
检验分支与 P 值修复），仅用于追溯，不参与运行。
