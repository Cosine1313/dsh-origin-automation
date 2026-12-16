# API 与 CLI 速查

所有 Python 示例假设 `scripts/` 在 `sys.path` 上：

```python
import sys
sys.path.insert(0, "scripts")
```

## 模块分工

| 模块 | 职责 |
|---|---|
| `origin_config` | 环境探测、前置检查、输出路径规范 |
| `origin_presets` | 期刊预设、配色 |
| `origin_plot` | COM 底层封装（工作簿、出图、样式、导出、存工程） |
| `origin_nature` | 数据驱动出图、spec 解析、数据体检、像素核验 |
| `origin_qa` | 交付前质量门禁 |
| `origin_kit` | 命令行入口 |

## CLI

```bash
python scripts/origin_kit.py <子命令> [参数]
```

| 子命令 | 关键参数 | 退出码 |
|---|---|---|
| `doctor` | `--json` | 0 通过 / 3 有 FAIL |
| `env` | `--json` | 0 找到 / 3 没找到 |
| `init` | `--dir` `--name` `--force` | 0 |
| `plot` | `--data` `--spec` `--set` `--out` `--project` `--name` `--journal` `--column` `--width` `--height` `--formats` `--opju-only` `--dpi` `--legend-pos` `--sheet` `--dry-run` `--json` `--interactive` `--answers` `--accept-defaults` `--show` `--close` `--reuse` `--keep-project` `--allow-formula` | 0 / 1 / 2 / 3 |
| `batch` | `--manifest` `--out` `--project` `--continue-on-error` `--json` | 0 / 4 |
| `verify` | `--png` `--tif` `--width-mm` `--height-mm` `--dpi` `--tif-dpi` `--json` | 0 / 1 / 2 |

退出码：0 成功；1 参数或数据错；2 出图/门禁失败；3 环境不满足；4 批量有失败项；5 数据有歧义，等待用户确认。

加 `--json` 时 stdout 只输出一个 JSON 对象（可直接 `json.load`），
人读信息与诊断全部走 stderr。

## origin_config

| 接口 | 说明 |
|---|---|
| `detect_origin()` | 环境变量 → 注册表 → 目录扫描；找不到抛 `OriginNotFoundError` |
| `detect_python()` | 当前解释器版本 |
| `find_python_with_deps()` | 扫描本机解释器，返回 `{exe, version, ok, missing}` 列表 |
| `preflight(verbose=True)` | 返回 `{ok, checks, origin, python}`；**不启动 Origin** |
| `ensure_ready()` | 有 FAIL 抛 `PreflightError` |
| `running_origin_pids()` | 正在运行的 Origin64.exe PID |
| `output_paths(out_root, project, fig_id, create=False)` | 标准输出路径字典 |
| `default_spec_record(...)` | spec.json 的默认结构 |

## origin_presets

| 接口 | 说明 |
|---|---|
| `PRESETS` | `nature` / `acs` / `rsc` 三套预设 |
| `get_preset(name)` | 取预设 |
| `normalize_column("single")` | 栏宽别名归一 |
| `resolve(journal, column, width_mm=None, height_mm=None, dpi=None)` | 解析成具体 `width_mm` / `height_mm` / dpi / 字号 / 线宽 |
| `palette("wong")` | 取配色；支持 `wong` / `okabe_ito` / `gray` |

## OriginPlotter

支持 `with`；`quit()` 结束 Origin 进程。

| 方法 | 关键参数 | 说明 |
|---|---|---|
| `new_project()` | — | 新建工程（会清空当前工程） |
| `new_workbook(name)` | — | 新建工作簿，返回**短名**（Book1）；长名仅显示用 |
| `write_data(rows, book, missing="gap")` | 行优先二维列表 | 缺失写 NaN，保持行号；列为空或非数值抛错 |
| `activate(short_name)` | — | 按短名激活，失败抛错 |
| `write_table(headers, rows, book)` | 表头 + 数据 | 写数 + 列长名（图例文字） |
| `set_column_names(names, book)` | — | `wks.colN.lname$` |
| `set_col_types(types, book)` | `["X","Y","Y"]` | 4=X 1=Y 2=YErr 3=Disregard 5=Z |
| `plot(iy, kind, book, expect)` | `iy` 双括号 | 出图并校验 |
| `plot_multi(y_cols, kind, book, expect)` | 列号列表 | 自动拼双括号 |
| `dataplot_count()` | — | 唯一可信的出图判据 |
| `verify_plot(n)` | — | 不符抛 `PlotFailed` |
| `set_page(width_mm, height_mm, margins_mm=None)` | 毫米 | 设页面（mil）与图层（%） |
| `page_size()` | — | 读回页面尺寸 |
| `set_axis_titles(x, y, z)` | 文本 | `label -xl/-yl` |
| `set_scale(axis, frm, to, log)` | — | 轴范围/对数 |
| `set_text_sizes(axis_title_pt, tick_pt, legend_pt, legend=True)` | 磅 | 返回每项 `{requested, ok, read}`；legend=False 时删除图例 |
| `set_font(family="Arial")` | 字体名 | 返回 `{index, readback, ok, mismatch}`；用 `font(Arial)` 取索引 |
| `remove_legend()` | — | Destroy 图例并验证剩余 0 |
| `set_axis_rotation(x_deg, y_deg)` | 度 | 横向条图设 0 使标题水平 |
| `format_title(pt, left_mm, top_mm)` | 磅 | 图内标题字号与位置，放在页面上方留白 |
| `place_legend(position="top-right", pad_mm=2.0, top_mm=2.0)` | 五个位置 | 按 mil 定位，返回四边与 `inside` |
| `legend_box()` | — | 读回图例 left/top/width/height |
| `set_curve_colors(colors, line_width=None, symbol_size=None, symbol_kinds=None)` | RGB 列表 | 逐条样式；线宽按磅换算 |
| `read_curve_colors()` | — | 读回颜色 |
| `read_curve_styles()` | — | 读回颜色/线宽/符号 |
| `export(out_dir, filename, fmt, dpi, width_inch)` | — | 单格式导出，带像素上限保护 |
| `export_set(...)` | — | 多格式一套 |
| `save_project(path)` | — | 固定 `save -di` |
| `load_project(path)` | — | 载入 `.opju` |
| `set_checked(name, value)` | — | 写属性并读回 `(ok, value)` |
| `run(ltl)` / `var(name)` / `svar(name)` | — | 执行 LabTalk / 读数值 / 读字符串 |

常量：`PLOT_BY_NAME`、`PLOT_LINE`(200)、`PLOT_SCATTER`(201)、
`PLOT_LINE_SYMBOL`(202)、`PLOT_COLUMN`(203)、`PLOT_BOX`(206)、`PLOT_BAR_H`(215)。

## origin_nature

| 接口 | 说明 |
|---|---|
| `read_table(path, allow_formula=False, sheet=None)` | → `(headers, rows, meta)`；公式列抛 `FormulaColumnError` |
| `validate_data(headers, rows, spec=None)` | → `{"errors": [], "warnings": []}` |
| `parse_spec(text_or_dict)` | → dict；未知键进 `_unknown` |
| `prepare_job(data, spec, out_root, project, name, ...)` | → 唯一执行计划；有歧义抛 `NeedsConfirmation`，不猜 |
| `NaturePlotter(visible=False)` | 继承 `OriginPlotter` |
| `.figure(data, spec, out_root, project, name, ...)` | 全流程；先存 `.opju` 再导图片，返回 info（含 `qa`） |
| `.apply_nature_style(width, colors, legend, height_mm)` | 2.x 兼容壳：set_page + 字号 + 配色 + 图例 |
| `.export_nature(out_dir, name, width_in, dpi, formats, png_dpi)` | 按预设导出 |
| `.palette(name)` | 取配色 |
| `probe_png(png, wong=None)` | 像素统计与 Wong 命中 |
| `ascii_view(png, w=76, h=24)` | ASCII 降采样直视 |

`figure()` 返回的 info：

| 字段 | 含义 |
|---|---|
| `n_curves` / `n_series_expected` | 实际 / 预期曲线数 |
| `colors_unique` / `color_ok` | 唯一色值数 / 是否逐条生效 |
| `width_mm` / `height_mm` | 目标图幅 |
| `geom` / `page` | `set_page` 结果 / 读回页面 |
| `font_sizes` / `legend_box` | 字号读回明细 / 图例四边 |
| `font_family` / `font_index` / `font_readback` | 字体名 / 索引 / 逐属性读回 |
| `legend_on` | 是否启用图例（false 时已删除） |
| `visibility` | 每系列可见点数、总点数、坐标范围 |
| `opju` / `primary_output` / `opju_only` | 主产物工程 / 同左 / 是否只出工程 |
| `files` / `spec_file` / `spec_text` / `qa_file` / `data_snapshot` | 图片与留档 |
| `data_checks` | 数据体检结果 |
| `preset` | 解析后的期刊预设 |
| `qa` | 门禁报告，`qa["ok"]` 为最终结论 |

## origin_qa

| 接口 | 说明 |
|---|---|
| `audit(info, preset, expect_curves=None)` | 全量门禁 |
| `verify_files(png, tif, width_mm, dpi, tif_dpi)` | 只查文件 |
| `print_report(rep)` | 终端表格 |
| `axis_label_lint(label)` | 单位括号 lint |

## 异常

| 异常 | 触发 |
|---|---|
| `OriginNotFoundError` | 找不到 Origin 或 COM 连不上 |
| `OriginSessionBusy` | 已有 Origin 实例在运行且未 `reuse=True` |
| `NeedsConfirmation` | 表/轴/列/行范围/图型不明确，需先问用户 |
| `PreflightError` | 前置检查有 FAIL |
| `PreflightError` | 前置检查有 FAIL |
| `PlotFailed` | 出图/导出未生效 |
| `FormulaColumnError` | Excel 公式列 |
| `ValueError` | spec/数据/路径参数错误 |

## 常用组合

```python
import sys
sys.path.insert(0, "scripts")
from origin_nature import NaturePlotter
from origin_qa import print_report

p = NaturePlotter(visible=False)
try:
    info = p.figure(
        data="data.xlsx",
        spec={"x": "Concentration (nM)", "y": "Response (a.u.)",
              "plot": "line_symbol", "journal": "nature", "column": "single"},
        out_root="out", project="paper1", name="Fig1",
    )
    print_report(info["qa"])
    assert info["qa"]["ok"]
finally:
    p.quit()
```

底层细粒度控制：

```python
from origin_plot import OriginPlotter

with OriginPlotter(visible=False) as op:
    op.new_project()
    op.new_workbook("B1")
    op.write_table(["Time", "A", "B"], rows, book="B1")
    op.set_col_types(["X", "Y", "Y"], book="B1")
    op.plot_multi([2, 3], kind="line_symbol", book="B1", expect=2)
    op.set_page(89, 60)
    op.set_axis_titles(x="Time (min)", y="Signal (a.u.)")
    op.set_text_sizes(7, 7, 7)
    op.place_legend()
    op.set_curve_colors([(230, 159, 0), (86, 180, 233)], line_width=1.0)
    op.export("out", "Fig1", "png", dpi=300, width_inch=89 / 25.4)
    op.save_project("out/Fig1.opju")
```
