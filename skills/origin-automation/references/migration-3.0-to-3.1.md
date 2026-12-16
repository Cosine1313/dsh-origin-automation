# 从 3.0 升级到 3.1

3.1 是**正确性修复版**，不是功能扩张。默认行为有两处变化，自定义脚本需注意
几个返回结构。

## 行为变化（会影响日常使用）

| 变化 | 3.0 | 3.1 |
|---|---|---|
| 已有 Origin 会话 | WARN 后继续，`NewProject()` 清空工程 | **默认拒绝，退出码 3**；`--reuse` 才复用 |
| 缺失值 | 按列删除 None，后续行上移，X–Y 错位 | 写 NaN 保留行位，图上显示间隙 |
| 批处理 QA 失败 | 继续跑下一图 | 默认首错停止，后续记 `skipped` |
| 旧输出文件 | 可能被当成本次成功 | 检查 mtime，旧文件直接失败 |
| 页高 32 mm | 被静默夹到 35 mm | 允许（下限 30 mm），记录 requested/applied/readback |
| ACS TIFF 默认 | 文档 600 / 代码 1200 不一致 | 统一 1200 |
| `--json` | 人读输出混在 stdout | stdout 纯 JSON，诊断走 stderr |

## API 变化（自定义脚本需改）

| 接口 | 3.0 | 3.1 |
|---|---|---|
| `new_workbook(name)` | 返回 Execute 布尔 | 返回**短名**（Book1）；后续操作必须用它 |
| `write_data(rows, book)` | 按列删 None | 缺失写 NaN；全空列/非数值抛 `PlotFailed` |
| `set_text_sizes(...)` | 返回 `{name: (ok, value)}` | 返回 `{name: {requested, ok, read}}` |
| `set_font(...)` | 返回 int 索引 | 返回 `{index, readback, ok, mismatch}` |
| `place_legend(...)` | `(pad_mm, top_mm)` | `(position, pad_mm, top_mm)`，返回四边与 `inside` |
| `set_page(...)` | 返回 `{width_mm, height_mm, layer_pct}` | 增加 `requested/applied/readback/ok` |
| `figure(formats=...)` | 默认四格式元组 | 默认 `None`，走 spec/预设 |
| `OriginPlotter.quit()` | 无条件 Exit | 只关本任务启动的实例；`quit(force=True)` 强制 |

兼容保留：`figure()` 旧参数、`read_table`、`probe_png`、`ascii_view`、
`apply_nature_style`、`WONG` 常量。

## 升级步骤

1. 备份旧目录。
2. 覆盖 `scripts/`、`SKILL.md`、`references/`、`README.md`、`CHANGELOG.md`。
3. 跑离线测试：`python -m unittest discover -s tests -p "test_offline.py" -v`。
4. 关闭 Origin，跑一张示例，确认 28 项左右全 PASS：
   `python scripts/origin_kit.py plot --data examples/demo.csv --spec examples/Fig1.spec ...`
5. 跑运行时测试：`python -m unittest tests.test_runtime -v`。
6. 旧图建议用新 spec 重跑；旧 `.opju` 仍可打开，但旧版图层宽度可能是错的。

## 旧 spec 需要改的地方

| 旧写法 | 3.1 行为 |
|---|---|
| `legend: false` | 现在会真正删除图例；box 图必须这样写 |
| `height: 32` | 不再被夹到 35，按 32 出图 |
| `width: 89mm` | 3.0 也报错；写 `89` |
| `colors: gray` 且系列 >4 | 启动 Origin 前报错，换 `wong` |
| `dpi: 600` + CLI `--dpi 1200` | 显式 CLI 优先，TIFF 1200 |

## 回滚

保留 3.0.1 目录即可回滚。注意 3.0 的缺失值错位和箱线图图例问题仍在，
回滚后不要用带空值的数据直接投稿。
