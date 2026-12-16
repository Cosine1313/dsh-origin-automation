# 故障排查

按症状查。每条给「先做什么」和「为什么」，最后附一次性收集诊断信息的命令。

## 0. 先跑体检

```bash
python scripts/origin_kit.py doctor
```

`FAIL` 必须修，`WARN` 看情况。`doctor` 只做静态检查，报告会明确写
「COM 连接未验证」，不要把 PASS 当成已连通。

## 0.5 提示已有 Origin 会话（退出码 3）

3.1 默认拒绝连接已在运行的 Origin，避免 `NewProject()` 清空未保存工程。

- 保存并关闭 Origin，再跑命令。
- 确需复用：加 `--reuse`，会新建工程，当前工程内容仍会丢。
- 不要为了绕过提示去全局 `taskkill`；先确认是不是你自己的编辑会话。

---

## 0.6 退出码 5：数据有歧义

3.3 起，表/轴/列/行范围/图型不明确时不会出图，退出码 5，并给出 `questions`。

- 终端：加 `--interactive` 逐项选择。
- 非交互：加 `--answers answers.json`。
- 用户明确同意默认值：`--accept-defaults`。
- 不要为了“先出图”反复加 `--accept-defaults`；先确认列的物理含义与单位。

---

## 1. 连不上 Origin

**症状**：`Dispatch 连不上`、`Invalid class string`、`无法连接 Origin`。

1. 手动打开 Origin 一次，确认能正常进入界面（首次启动常有许可/更新弹窗）。
2. 管理员 PowerShell 注册 COM：

   ```powershell
   & "<安装目录>\Origin64.exe" /regserver
   ```

3. 设环境变量后重开终端：

   ```powershell
   setx ORIGIN_EXE "D:\...\Origin2021\Origin64.exe"
   ```

4. 确认用的是 Windows Python，不是 WSL/msys 的 Python。

工具探测顺序：`ORIGIN_EXE`/`ORIGIN_HOME` → 注册表 → 常见目录扫描
（要求目录含 `Themes\`，可排除空壳残留目录）。

---

## 2. 图总是上一张 / 多次导出逐字节相同

**原因**：上次异常退出留下卡死的 `Origin64.exe`，COM 连到死存根，
所有导出都读同一张旧图。3.1 的 `export()` 会检查文件 mtime，
旧文件不会再被当成本次成功，但死存根仍会让新导出失败。

确认该进程不是你的编辑会话后，再清理：

```bash
taskkill /F /IM Origin64.exe
python scripts/origin_kit.py doctor
```

判别：正常冷启动 Dispatch 约 5–6 秒；**0 秒返回**通常就是死存根。

---

## 3. 出图成功但图是空的

按顺序查：

1. 工作表是否在 `plotxy` 之前激活（`win -a <book>`）。不激活时
   `plotxy` 返回 True，但数据没进图层。
2. 多曲线 `iy` 是否用了双括号：`((1,2),(1,3))`。单括号会静默失败。
3. 数据是否来自 Excel 公式列。openpyxl 不计算公式，读回是 `=ROUND(...)`
   字符串，曲线数正常但图内空白。工具会抛 `FormulaColumnError`。
4. `DataPlots.Count` 是否为 0。只认这个数，不信 `plotxy` 返回值。

## 3.5 数据里有空值 / 担心错位

3.1 起空值写成 NaN，保留行号，图上表现为间隙，不会再出现后续行整体上移。
如果看到 `data_quality WARN`，那是提示有空值，不是错误。

要确认某一行是否真的缺失，看 `_data/<fig_id>.data.csv`：对应位置为空。
若空值导致某列不足 2 个有限点（散点 1 个），会在启动 Origin 前直接报错。

---

## 4. 图被压成一条竖线 / 只占页面左边一小块

**原因**：`layer.width` 的单位是**页面百分比**，不是英寸或毫米。
2.x 把 89 mm 对应的小数写进 `layer.width`，图层只剩 3.5% 宽。

正确做法：

```python
op.set_page(89, 60)   # page.width/height 用 mil；layer.* 自动换算成百分比
```

自己写 LabTalk 时：

```lt
page.width = 3504;      // 89 mm × 1000/25.4，单位 mil
page.height = 2362;     // 60 mm
layer.left = 13.48;     // 百分比
layer.width = 84.27;    // 百分比
```

---

## 5. 图例只剩一行 / 被裁掉一半

**原因**：Origin 默认把 `legend.top` 设为负值（本机实测 -122 mil），
缩小字号后图例框变矮，前几行跑到页面外。

修：

```python
op.run("legend.fsize = 7;")
op.place_legend("outside-top")   # 放图外上方，不盖数据
```

或手动：

```lt
legend.left = 2400;    // mil
legend.top = 150;      // mil
```

箱线图上 `legend -r;` 会**重建**一个统计图例（含中位数/均值等），不是删除。
要删除用 `legend: false`（3.1 会 `Destroy()` 并验证剩余 0），或：

```python
op.remove_legend()
```

图例盖住数据时，用 spec 的 `legend_pos` 换位置：
`outside-top` / `top-right` / `top-left` / `bottom-right` / `bottom-left`。

---

```lt
legend.left = 2400;    // mil
legend.top = 150;      // mil
```

`legend -fs 7` 不是字号命令，会生成奇怪文本，别用。

---

## 6. 字号改了没反应

| 想改 | 正确属性 | 无效写法 |
|---|---|---|
| 轴标题 | `xb.fsize` / `yl.fsize` | `layer.x.title.pt` |
| 刻度标签 | `layer.x.label.pt` / `layer.y.label.pt` | `layer.x.ticks.label.pt` |
| 图例 | `legend.fsize` | `legend.pt`、`legend.font.size` |
| 线宽 | 每条曲线的 `line.width` | `layer.lwidth` |
| 网格 | 无有效属性，默认无网格 | `layer.x.grid.majorType` |
| 上/右边框 | 无有效属性，默认无框 | `layer.x.opposite` |

写入后读回确认：

```python
print(op.var("xb.fsize"), op.var("legend.fsize"))
```

---

## 7. 分辨率不对 / Origin 卡死

`expGraph` 的分辨率在 `tr2.<fmt>.dotsperinch`，不在 `tr1`。
`tr1.unit` 取值：0=inch，1=cm，2=pixel。

典型错误是把 300 写进 `tr1.width`，得到 300 英寸画布（9 亿像素），
Origin 直接拖死。`export()` 内置 8000 万像素上限，会在执行前报错。

检查 TIFF 实际 dpi：

```bash
python scripts/origin_kit.py verify --tif Fig1.tif --tif-dpi 600
```

---

## 8. 工程保存成 `.opju.oggu`

`save -i` 只保存当前窗口，产物是单窗口 `.oggu`。必须用 `save -di`。

```python
op.save_project("out/Fig1.opju")   # 内部固定 save -di，并检测双扩展名
```

---

## 9. 导入 Excel 报错

| 报错 | 原因 | 修法 |
|---|---|---|
| `FormulaColumnError` | 有公式列 | Excel 里复制 → 选择性粘贴为值 |
| `不支持的输入格式 .xls` | openpyxl 读不了老格式 | 另存为 .xlsx 或 CSV |
| `解析后无有效数值行` | 全是文本/合并单元格 | 整理成「首行表头 + 数值矩阵」 |
| `工作表 X 不存在` | `--sheet` 写错 | 不传 `--sheet` 用活动表，或核对表名 |

---

## 10. 中文乱码

图内中文需要中文字体，本版不自动切换。三个选择：

1. 轴标题改英文（推荐，投稿本来就该英文）；
2. 在 Origin 里手动给文本对象设中文字体后另存模板；
3. 图内不放中文，中文写在图注里。

Nature/ACS/RSC 的图内标题通常也不放，标题归图注。

---

## 11. 批量出图错位

- 每张图必须独立工作簿（`figure()` 已做）。
- 每张图一次走完「建 → 绘 → 导 → 存」，不要跨图切换。
- 逐图断言 `n_curves` 与 `colors_unique`；不符立即停。
- Origin 单实例，**不要并发**。批量串行跑，复用同一会话。

---

## 12. 一次性收集诊断信息

```bash
python scripts/origin_kit.py doctor --json > diag.json
python scripts/origin_kit.py env >> diag.json
python -c "import sys,platform;print(sys.version, platform.platform())" >> diag.json
```

再附上：

- 出图命令（含 `--set`）
- `<fig_id>.qa.json`
- `<fig_id>.spec.json`
- 完整报错文本

有这四样，绝大多数问题不用远程就能定位。
