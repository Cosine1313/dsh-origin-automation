# 从 2.x 升级到 3.0

3.0 不是加功能，而是**修正 2.x 里几处会静默出错的地方**。
如果你的图是 2.x 出的，建议全部重跑一遍。

## 为什么必须改

2026-10-21 在 OriginPro 2021 上重新逐项实测，发现：

| 2.x 的说法 | 实测结果 |
|---|---|
| 206 是「线+符号」 | **206 是箱线图**。2.x 的 `line_symbol` 实际一直出箱线图 |
| 203 是「分组竖柱」 | 正确 |
| `layer.width = 3.5` 设栏宽 | `layer.width` 是页面**百分比**，3.5 = 3.5%，图层被压成竖条 |
| `layer.lwidth = 1.0` 设线宽 | 属性不存在，读回恒为 0，线宽从未被改过 |
| 轴标题字号走 `layer.x.label.pt` | 那是刻度标签。轴标题是 `xb.fsize` / `yl.fsize` |
| 图例随字号自适应 | 图例 top 默认负值，缩小字号后前几行被裁掉 |
| `preflight` 只读检查 | 会 Dispatch 并 `Exit()`，可能关掉你正在编辑的工程 |

2.x 的自检之所以「通过」，是因为只断言了曲线数与颜色唯一性，
没有检查页面几何、像素宽、字号、图例位置。3.0 把这些都变成门禁。

## 破坏性变更

### 1. `plot` 取值

| 2.x | 3.0 |
|---|---|
| `line_symbol` → 206（实际箱线图） | `line_symbol` → 202（真正的线+符号） |
| `line_clean` → 202 | `line_clean` → 200（折线） |
| `scatter` → 202 | `scatter` → 201（散点，限单系列） |
| `column` → 203 | 不变 |
| `bar` → 204（实际堆叠面积） | `bar` → 215（横向分组条图） |
| 新增 | `box` → 206 |

旧 spec 里的 `line_symbol` 会自动用 202，不需要改文件，但**图会变**（变对）。

### 2. 页面尺寸

2.x 的 `apply_nature_style(width=...)` 会写 `layer.width`，3.0 删除该行为，
改为 `set_page(width_mm, height_mm)`。自己调 `apply_nature_style` 的代码
需要改成：

```python
# 2.x
p.apply_nature_style(width="single")

# 3.0
p.set_page(89, 60)
p.set_text_sizes(7, 7, 7)
p.set_curve_colors(colors, line_width=1.0, symbol_size=5)
p.place_legend()
```

`apply_nature_style` 仍保留为兼容壳，内部转调上面四步。

### 3. `.xls` 不再声称支持

2.x 文档写支持 `.xls`，但 openpyxl 读不了，实际会失败。
3.0 明确报错并提示另存 `.xlsx` 或 CSV。

### 4. `figure()` 返回值增加字段

新增 `geom`、`page`、`font_sizes`、`legend_box`、`data_checks`、`preset`、
`qa`、`qa_file`。旧字段全部保留，读取 `info["files"]` 的代码不受影响。

### 5. CLI 是新增的

2.x 只能写 Python。3.0 加了 `origin_kit.py`，六个子命令，退出码有语义。
CI 里可以直接用退出码判断。

## 兼容保留

| 接口 | 状态 |
|---|---|
| `NaturePlotter.figure(data, spec, out_root, project, name)` | 保留，参数只增不改 |
| `read_table(path)` | 保留，新增 `sheet=` |
| `probe_png` / `ascii_view` | 保留 |
| `save_project` / `load_project` | 保留 |
| `WONG` / `WONG_HEX` / `WONG_NAMES` | 保留 |
| `PLOT_BY_NAME` | 保留，`area`/`stack_column` 移除 |

## 升级步骤

1. 备份旧目录（`origin-automation` 整个复制一份）。
2. 用 3.0 覆盖 `scripts/`、`SKILL.md`、`references/`。
3. 重装依赖（不需要新包，确认 `Pillow<14`）。
4. 跑 `python scripts/origin_kit.py doctor`。
5. 用 `examples/Fig1.spec` 跑一张，确认门禁 20 项全 PASS。
6. 把旧项目的 spec 逐张重跑，对比新旧 PNG。**宽度、字号、图例位置都会变**，
   这是修正，不是退化。
7. 旧 `.opju` 仍可打开；但里面的图层宽度是错的，建议用 3.0 重出。

## 旧 spec 需要改的地方

| 旧写法 | 问题 | 新写法 |
|---|---|---|
| `width: single` | 仍可用 | 不变 |
| `width: 89` | 2.x 不认 | 3.0 认，单位 mm |
| `grid: false` | 3.0 无法真正控制网格 | 删掉，默认无网格 |
| `colors: wong` | 可用 | 不变 |
| `series: A,B,C` | 仅作核对，不写入图 | 改用表头，表头即图例 |

## 回滚

旧版本完整保留在 `CHANGELOG.md` 对应版本的记录里。
需要回滚时，把备份目录复制回去，并注意 2.x 的图不要再用于投稿。
