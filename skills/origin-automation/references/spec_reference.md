# spec 参考

spec 是一段 `键: 值` 文本，也可以传 Python dict。
`#` 后面是注释，行尾注释也支持。

```text
x: Concentration (nM)          # 轴标题，单位放括号内
y: Fluorescence (a.u.)
plot: line_symbol
journal: nature
column: single
```

## 全部键

| 键 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `x` | 文本 | 空 | X 轴标题。建议写成 `物理量 (单位)` |
| `y` | 文本 | 空 | Y 轴标题 |
| `sheet` | 文本 | 空 | Excel 工作表名；多表不写会要求确认 |
| `x_col` | 数字/文本 | 1 | X 列（1-based 列号或表头名）；`__row__` 表示用行号 |
| `y_cols` | 文本 | 全部数值列 | Y 列，如 `2,3` 或 `A,B`；`numeric` 表示全部数值列 |
| `title` | 文本 | 空 | 图内标题。Nature/ACS/RSC 一般不放图内标题，会触发 WARN |
| `plot` | 枚举 | `line_symbol` | `line` / `line_symbol` / `scatter` / `column` / `box` / `bar` |
| `journal` | 枚举 | `nature` | `nature` / `acs` / `rsc` |
| `column` | 枚举 | `single` | `single` / `1.5` / `double` |
| `width` | 数字或枚举 | 按预设 | 毫米；也可写 `single`/`1.5`/`double` 覆盖 `column` |
| `height` | 数字 | 按预设 | 毫米。范围 30–期刊上限，超出报错 |
| `legend` | 布尔 | `true` | 关掉时删除图例对象（Destroy），不是 `legend -r` |
| `legend_pos` | 枚举 | 3–4 系列 `outside-top` | `outside-top` / `top-right` / `top-left` / `bottom-right` / `bottom-left` |
| `colors` | 枚举 | `wong` | `wong` / `okabe_ito` / `gray` |
| `logx` / `logy` | 布尔 | `false` | 对数轴；数据含 ≤0 会报错 |
| `drop_suspect` | 布尔 | `false` | 是否排除含 Mean/SD/备注的表尾行；通常由确认答案写入 |
| `accept_unitless` | 布尔 | `false` | 显式接受无单位轴标题；通常由确认答案写入 |
| `xrange` / `yrange` | 文本 | 空 | `0,100` 或 `0~100` |
| `line_width` | 数字 | 1.0 | 磅。Origin 内部按 1 单位≈0.66 pt 换算 |
| `symbol_size` | 数字 | 5 | 符号大小（Origin 的 `symbol.size`） |
| `font_axis` | 数字 | 7 | 轴标题字号码（`xb.fsize`/`yl.fsize`） |
| `font_tick` | 数字 | 7 | 刻度标签字号（`layer.x.label.pt`） |
| `font_legend` | 数字 | 7 | 图例字号（`legend.fsize`） |
| `font_family` | 文本 | `Arial` | 全图字体。换字体需本机已安装，如 `Helvetica` |
| `dpi` | 数字 | 按预设 | 覆盖 **TIFF/线条图** dpi；PNG 预览仍用预设 |
| `formats` | 文本 | `png,tif,pdf,eps` | 逗号分隔；`opju` 表示工程，写 `opju` 可只出工程 |

别名（大小写不敏感）：`xlabel`→`x`，`ylabel`→`y`，`palette`/`theme`→`colors`，
`kind`/`type`→`plot`，`colwidth`→`column`，`figure_width`→`width`。

## 字体

默认全图 Arial：轴标题、刻度标签、图例、图内标题统一设置。

## 只出工程

```text
formats: opju
```

等价于 CLI 的 `--opju-only`：只保存 `.opju`、数据快照、spec 与 qa，
不导 PNG/TIF/PDF/EPS。`.opju` 总是先于图片保存。

Origin 的字体属性是**数字索引**，直接写字体名不会生效：

```python
xb.font = "Arial"        # 无效
xb.font = font(Arial)    # 正确，Arial 索引 207
```

`font_family` 写 `Helvetica` 也可以，前提是本机装了该字体；找不到时工具会
直接报错，不会静默退回默认字体。

布尔值接受 `true/false`、`1/0`、`yes/no`、`on/off`、`是/否`。

## 三种写法

文件：

```text
# work/Fig1.spec
x: Time (min)
y: Signal (a.u.)
plot: line_symbol
```

命令行逐项覆盖：

```bash
--set "x=Time (min)" --set "y=Signal (a.u.)" --set plot=line_symbol
```

Python dict：

```python
spec = {"x": "Time (min)", "y": "Signal (a.u.)", "plot": "line_symbol",
        "journal": "acs", "column": "double"}
```

优先级：显式 CLI/函数参数 > spec 文件 > batch defaults > 期刊预设。
`--set` 属于显式参数，覆盖文件里的同名键。

## 数据约定

- 首行是表头，第一列是 X，其余每列一条 Y。
- 表头写入 Origin 列长名，**直接成为图例文字**。请写 `Sample A`，
  不要留 `B`/`C`/`D`。
- 空单元格保留行位置，写成 NaN，图上显示为间隙；快照对应位置留空。
- 每列至少 2 个有限值（散点 1 个）；NaN/Inf 直接拒绝并报告行号。
- 整行无数值的行被丢弃，数量记在 `meta["dropped_rows"]`。
- Excel 公式列会被拒绝（`FormulaColumnError`）。先「选择性粘贴为值」。
- 老式 `.xls` 不支持，另存为 `.xlsx` 或 CSV。

## 数据不明确时必须先确认

以下任一情况，`prepare_job()` 会抛 `NeedsConfirmation`，CLI 退出码 **5**，
不启动 Origin、不出图：

- Excel 多工作表且没写 `sheet`。
- 首列表头为空/`C1`/序号，或首列非数值。
- Y 列表头为空，或某列含文本。
- `x` / `y` 为空，或没有单位括号。
- 没写 `plot`。
- 存在 `Mean/SD/备注` 等表尾行。

终端交互：

```bash
python scripts/origin_kit.py plot ... --interactive
```

非交互（agent）用 answers：

```json
{"sheet": "Data2", "x_col": 2, "y_cols": "3,4",
 "x_title": "Concentration (nM)", "y_title": "Response (a.u.)",
 "plot": "line_symbol", "data_range": "drop"}
```

```bash
python scripts/origin_kit.py plot ... --answers answers.json
```

`--accept-defaults` 只在用户明确同意“用默认值”时使用；它不是绕过确认的常规开关。

## box 图的特殊之处

`plot: box` 时，每个 Y 列画成一个箱，X 列**不参与**，箱的标签来自列名。
所以：

- `x` 轴标题应写组别含义（如 `Group`），不是浓度；
- 建议 `legend: false`，因为 x 轴标签已经标了组名。

## 常见错误

| 写法 | 问题 |
|---|---|
| `x: Concentration nM` | 单位没括号，会 WARN；写 `Concentration (nM)` |
| `plot: line+symbol` | 可用，但建议统一写 `line_symbol` |
| `width: 89mm` | 解析失败。只写数字 `89` |
| `height: 200` | 超过 Nature 170 mm 上限，报错 |
| `colors: rainbow` | 未知配色，报错并列出可用项 |
| `journal: Nature` | 大小写不敏感，可用 |
| 未知键 | 不静默丢弃，`_unknown` 里会列出来 |

## 与旧版的差异

2.x 的 `width` 只接受 `single/1.5/double`；3.0 也可以直接给毫米。
2.x 的 `grid` 键仍被解析，但**代码无法真正控制网格**（Origin 的属性写入无效），
默认无网格，建议不要写这个键。
