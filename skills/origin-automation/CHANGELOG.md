# CHANGELOG

## 3.3.0（2026-10-29）

数据不明确时强制确认，禁止猜。

### 新增

- **歧义门禁**：`prepare_job()` 在启动 Origin 前检查工作表、X/Y 列、轴标题与单位、
  图型、表尾行；任一不明确就抛 `NeedsConfirmation`，不出图。
- CLI 退出码 **5**，输出结构化 `questions`（id / prompt / options / default / why）。
- `--interactive`：终端逐项询问。
- `--answers answers.json`：非交互传入选择。
- `--accept-defaults`：仅在用户明确同意默认值时使用。
- 批量预检同样拦截，JSON 返回每张图的问题；manifest 的 figure 可写 `answers`。
- `spec` 新增 `sheet`、`x_col`、`y_cols`、`drop_suspect`、`accept_unitless`。
- 支持 `x_col: __row__`（用行号作 X）与 `y_cols: 2,3` / `A,B` 选列。

### 强制确认的触发条件

- Excel 多工作表且未指定 `sheet`。
- 首列表头为空/`C1`/序号，或首列非数值。
- Y 列表头为空，或列内含文本。
- `x`/`y` 为空，或标题没有单位括号。
- 未指定 `plot`。
- 出现 Mean/SD/备注/平均等表尾行。

### 说明

- 正常、信息完整的数据不会多问；现有 spec 不受影响。
- `questions` 可直接转成 WorkBuddy 选择卡片；SKILL.md 已写明禁止自行填默认值。

## 3.2.0（2026-10-29）

`.opju` 主产物优先。

### 新增

- **工程先落盘**：`figure()` 现在先 `save -di` 保存 `.opju`，再导 PNG/TIF/PDF/EPS。
  即使后续导出或门禁失败，可编辑工程也已经存在。
- **`--opju-only`**：只输出 `.opju`、数据快照和 spec/qa，不导图片。
  spec 里写 `formats: opju` 等效。
- **主产物标识**：命令行第一行输出 `主产物 opju  <绝对路径>  (大小)`；
  `spec.json` 增加 `primary_output: "opju"`、`opju_only`；
  QA 第一条检查 `opju_primary`。
- QA 在仅工程模式下跳过 PNG/TIFF/PDF/EPS 检查，不会因为“没有图片”报 FAIL。

### 变更

- `formats` 允许 `opju`，与图片格式可混写（如 `opju,png`）。
- 默认仍出四格式图片 + 工程，但工程的保存顺序与展示位置提前。

## 3.1.0（2026-10-26）

按外部验收报告（F01–F14）逐项修复。核心变化：**不再让静默错误通过**。

### P0：数据与用户工程

- **F01 缺失值错位**：`write_data()` 旧版按列过滤 None，导致后续行整体上移，
  X–Y 错配（实测 `(1,10)/(2,空)/(3,30)` 画成 `(2,30)`）。现改为写入 NaN
  保留行号，Origin 显示为间隙；快照对应位置写空；空值以 `data_quality` WARN
  进入 QA。新增离线/运行时回归用例。
- **F02 已有会话保护**：默认拒绝连接已在运行的 Origin，避免 `NewProject()`
  清空未保存工程；`--reuse` 才复用。`--close` 只关闭本任务启动的实例；
  `quit(force=False)` 不误关用户会话。
- **F03 工作簿短名**：`newbook name:=X` 的 X 是长名，`win -a X` 实测返回
  False。`new_workbook()` 现在读取 `page.name$` 返回短名（Book1），后续
  写数/列名/出图全部绑定短名；激活失败直接抛错，不再忽略返回值。

### P1：版式、门禁与执行

- **F04 图型版式**：`legend=false` 改为 `Destroy()` 图例对象并验证为 0，
  修复箱线图 `legend -r` 反而重建统计图例；横向条图强制 `xb/yl.rotate=0`，
  轴标题不再竖排裁切；图例支持五个位置，默认 3–4 系列放图外上方，避免盖数据；
  图例边界检查四边。
- **F05 读回式门禁**：页面宽高改用 `page.width/height` 读回值；字号逐项比较
  请求值与读回值；字体校验逐属性读回；读不到一律 FAIL/WARN，不补 PASS。
- **F06 像素/文件误放行**：PNG 先读源 mode 再转换；TIFF 同时检查 X/Y dpi、
  像素尺寸与物理尺寸；`verify` 无输入直接失败；新增每系列可见点数统计，
  `yrange` 把数据全排除时 `data_visible` FAIL。
- **F07 批处理停机**：QA FAIL 与异常统一视为失败；默认首错停止，后续项记入
  `skipped`；预检阶段就拒绝颜色数不足等确定失败；`--continue-on-error` 才继续。
- **F08 统一预检**：新增 `prepare_job()`，dry-run / plot / batch 共用；
  不存在的 spec 路径、`width=89mm`、非法名称、多系列 scatter、NaN/Inf、
  单点折线均在启动 Origin 前报错；未知键不再静默忽略。
- **F09 优先级统一**：显式 CLI/函数参数 > spec > batch defaults > 期刊预设；
  `--dpi` 覆盖 TIFF/线条，PNG 用预设；`--formats` 显式时覆盖 spec；
  dry-run 计划与实际产物一致。
- **F10 旧产物防冒充**：`export()`/`save_project()` 检查 Execute 返回值与
  文件 mtime，旧文件不能计入本次成功；像素预检用真实页面高宽比。
- **F11 路径越界**：`project` 拒绝 `.`、`..`、分隔符、Windows 保留名；
  规范化后校验仍在 `out_root` 内；中文项目名保留。

### P2：诊断、性能与文档

- **F12 连接诊断**：默认超时 30 秒（`ORIGIN_CONNECT_TIMEOUT` 可调）；
  权限拒绝/未注册/服务器失败/模态框分别给提示；不再一律建议 taskkill。
- **F13 性能**：PNG 统计先缩略到 800 px；Excel 关闭两个 workbook；出图等待
  改为轮询（最多 3 秒）；删除全局 `Image.MAX_IMAGE_PIXELS=None`。
- **F14 入口与文档**：`init` 输出 PowerShell 可粘贴单行（`&` + 全引号）；
  `ORIGIN_HOME` 直接指向安装目录也能识别；ACS TIFF 默认 1200 dpi 与文档统一；
  版本号统一为 3.1.0；Pillow 缺失改为 FAIL（门禁依赖）；
  `--json` 时 stdout 只输出 JSON，人读信息走 stderr；数据警告并入 QA。
- 新增 `tests/`：18 个离线用例 + 4 个 Origin 运行时用例（Origin 已在运行则整组跳过）。
- 新增可编辑 `<fig_id>.spec` 与 `spec.json` 的 `data_snapshot` 字段，支持复跑。

### 兼容

- `figure()` 旧参数保留，新增 `journal/column/width_mm/height_mm/legend_pos`。
- 旧 spec 不需要改；`width: single` 等别名仍可用。
- 默认行为有两处变化：已有 Origin 会话会被拒绝；缺失值改为间隙而非删行。

## 3.0.1（2026-10-21）

字体修正版。3.0.0 的文档写着 Arial，但代码没有真正设置字族，实际出图仍是
Origin 默认的衬线字体。

### 修复

- **全图默认 Arial**：轴标题、刻度标签、图例、图内标题统一设置。
  新增 `set_font(family="Arial")`，返回字体索引。
- **字体写法**：Origin 的 `font` 属性是**数字索引**，`xb.font = "Arial"`
  实测无效（文件字节数与默认完全相同）；必须 `xb.font = font(Arial)`。
  本机 Arial 索引为 207，1 表示「跟随偏好设置」。
- **图内标题版式**：标题字号跟随轴标题，位置移到页面上方留白；
  有标题时顶部边距从 2 mm 增到 7 mm，避免压住 Y 轴顶端刻度。
  此前默认 22 pt、位于页面底部，会直接盖住 X 轴。
- **门禁新增 `font_family`**：字体索引 ≤1 判 FAIL，防止「写了但没生效」。
  标准单图检查从 19 项增至 20 项。
- 新增 spec 键 `font_family`（默认 `Arial`），可换 Helvetica 等本机已装字体；
  字体不存在时报错，不静默回退。

### 兼容

- `figure()` 签名不变，返回值新增 `font_family` / `font_index`。
- 旧 spec 不需要改，默认即 Arial。

## 3.0.0（2026-10-21）

以「先审计、再同类对比、后重写」的方式重构。核心不是加功能，而是修正
2.x 中会静默出错的地方，并把「图对不对」变成可测量的门禁。

### 修复（会导致图错但看不出来的问题）

- **plot 编号表重裁决**：2026-10-21 在 OriginPro 2021 上逐号出图，
  发现 2.x 的核心映射是错的——**206 是箱线图**，不是线+符号；
  203 是分组竖柱（这条是对的）；201 是散点且共用颜色；204 是堆叠面积。
  新的映射：line=200、line_symbol=202、scatter=201、column=203、box=206、bar=215。
  裁决图见 `references/plot_codes.png`。
- **页面几何修正**：`page.width/height` 单位是 mil，`layer.left/top/width/height`
  是页面百分比。2.x 把毫米对应的英寸小数写进 `layer.width`，图层只剩
  3.5% 宽，整张图被压成左侧一条竖线。新增 `set_page(width_mm, height_mm)`。
- **线宽真正生效**：`layer.lwidth` 属性不存在（写入无效、读回恒 0）。
  改为逐条曲线 `line.width`，并按实测标定 1 单位≈0.66 pt。
- **轴标题字号**：改用 `xb.fsize` / `yl.fsize`；`layer.x.label.pt` 只控制刻度标签。
- **图例**：默认 `legend.top` 为负值，字号缩小后前几行被裁掉，只剩最后一行。
  新增 `place_legend()`，按页面宽度用 mil 定位；字号走 `legend.fsize`
  （`legend -fs` 不是字号命令）。
- **列名即图例**：表头写入 `wks.colN.lname$`，图例不再显示 B/C/D。
- **前置检查改为无副作用**：2.x 的 `preflight` 会 Dispatch 并 `Exit()`，
  可能关掉用户正在编辑的工程；`_looks_alive()` 还会 `NewProject()` 清空工程。
  现在只读 exe 文件版本，不启动、不关闭 Origin。
- **残留进程判定**：从 FAIL 改为 WARN，并区分「正在编辑」与「卡死死存根」，
  不再一概要求 taskkill。
- `.xls` 不再声称支持（openpyxl 读不了），明确报错并建议另存 `.xlsx`/CSV。
- 删除无效属性调用：`layer.x.ticks.*`、`layer.x.opposite`、`layer.x.grid.majorType`。
  文档不再声称能控制网格与边框。

### 新增

- **CLI `origin_kit.py`**：`doctor` / `env` / `init` / `plot` / `batch` / `verify`，
  退出码 0/1/2/3/4 有语义，CI 可直接判断。
- **`env` 子命令**：扫描本机多个 Python，列出谁装了 pywin32/numpy，
  给出推荐解释器，解决「命令在别的终端能跑、在这里不能跑」。
- **`--dry-run`**：只解析数据与 spec、打印计划，不启动 Origin。
- **期刊预设模块 `origin_presets`**：Nature / ACS / RSC 的栏宽、高度上限、
  dpi、字号、线宽、符号大小集中管理；支持直接给毫米宽高。
- **数据体检 `validate_data`**：X 非单调/重复、Y 全等、空值、对数轴遇 ≤0、
  至少两列；错误阻止出图，警告随报告输出。
- **质量门禁 `origin_qa`**：19 项检查，覆盖曲线数、配色唯一性、页面宽、
  像素宽、TIFF dpi、RGB、空白、图例越界、字号区间、轴标题单位、可复现资产。
  报告写 `<fig_id>.qa.json`，`qa.ok` 是交付结论。
- **`set_checked`**：写属性后读回，避免「命令返回 True 但没生效」。
- **批量 manifest**：默认逐图断言，首个失败停止，可 `--continue-on-error`。
- **示例目录**：`examples/demo.csv`、`Fig1.spec`、`batch.json`、成品 PNG。
- **文档重写**：`README.md` 面向人（安装/下载/三步上手/FAQ），
  `SKILL.md` 面向 agent（边界/决策/流程/门禁），
  `references/` 增加 spec 参考、plot 编号裁决、故障排查、迁移指南。
- `test-prompts.json` 扩到 5 个场景。

### 变更

- `line_symbol` 输出从箱线图变为真正的线+符号（202）。
- `bar` 从 204（堆叠面积）改为 215（横向分组条图）。
- `line_clean` 映射到 200（折线）。
- `figure()` 返回值新增 `geom`/`page`/`font_sizes`/`legend_box`/
  `data_checks`/`preset`/`qa`/`qa_file`；旧字段保留。
- `apply_nature_style()` 保留为兼容壳，内部改为 `set_page` + 字号 + 配色 + 图例。
- 默认不在图内放标题；Nature/ACS/RSC 的标题归图注。

### 已知限制

- 仍只支持 Windows + Origin 桌面版；`.opju` 只能由 Origin 保存。
- 3D、等高线、双 Y 轴、多面板、拟合、统计检验未实测，不提供。
- 中文图内文本不做字体自动切换。
- ACS 线条图要求 1200 dpi，工具 TIFF 默认 600，需要时显式 `--dpi 1200`。
- 图例位置固定右上角；暂不支持自定义九宫格位置。

## 2.1.0（2026-10-13，发布版）

- 目录规范化：三个脚本移入 `scripts/`，SKILL.md 命令同步。
- frontmatter 补齐发布字段（display_name / description_zh / description_en /
  category / author），版本 2.0.0 → 2.1.0。
- 清除本机个人路径。
- 新增 `references/api_cheatsheet.md`、`references/journal_figure_specs.md`。
- 修复 `figure()` 未将 `out_root` 绝对化：Origin 的 expGraph 按 Origin
  进程工作目录解析相对路径，文件会落到意外位置。
- 新增最小可用示例与 `test-prompts.json`。

## 2.0.0（2026-10-03）

- 数据驱动出图（`read_table` + `NaturePlotter.figure`）。
- Nature 风格与 Wong 配色；期刊规格整套导出。
- 像素级与 ASCII 出图核验（`probe_png` / `ascii_view`）。
- 十条坑位档案与失败模式回退表。
