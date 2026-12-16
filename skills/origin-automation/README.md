# Origin 科研绘图自动化

把 Excel/CSV 数据交给本机的 Origin/OriginPro，直接产出可投稿的图：
Nature / ACS / RSC 栏宽、Arial 7 pt 字号、RGB、300–1200 dpi 的 TIFF/PDF/EPS，
外加一个能继续手改的 `.opju` 工程，以及一份可核验的质量报告。

- 缺失值保留行位置，不会把后续行画错位
- 默认拒绝复用已打开的 Origin，避免清空未保存工程
- `.opju` 是主产物：先落盘，再导图片；`--opju-only` 可只出工程
- 出图后按**读回值**检查页面、字号、字体、图例、可见点和文件，不信「命令返回 True」

- 不用在 Origin 里点菜单，也不用截图核对
- 不用记 plotxy 编号（网上流传的编号表有错）
- 出图后自动检查：页面宽、像素宽、dpi、RGB、空白、配色是否真的逐条生效
- 命令行一条命令，Python 里也能直接调用

---

## 1. 环境要求

| 项 | 要求 |
|---|---|
| 系统 | Windows（COM 仅 Windows 可用） |
| Origin | Origin / OriginPro，本版在 **2021（9.8.0.200）** 实测 |
| Python | 3.9+，必须是 **Windows Python**（WSL 的不行） |
| 依赖 | `pywin32`、`numpy`；读 Excel 加 `openpyxl`；核验图片加 `Pillow<14` |

```bash
pip install pywin32 numpy "Pillow<14" openpyxl
```

一台机器上常装多个 Python。先让工具自己找：

```bash
python scripts/origin_kit.py env
```

它会列出每个解释器以及缺哪个包，并给出推荐命令。

---

## 2. 安装

### 方式 A：放进 WorkBuddy 技能目录

把整个 `origin-automation/` 目录复制到技能根目录：

```text
%USERPROFILE%\.workbuddy\skills\origin-automation\
    SKILL.md
    scripts/
    references/
```

重开一个会话，技能列表里就能看到「Origin 科研绘图自动化」。

### 方式 B：只当 Python 工具用

把 `scripts/` 复制到项目里，或在代码里加路径：

```python
import sys
sys.path.insert(0, r"<path-to>/origin-automation/scripts")
from origin_nature import NaturePlotter
```

### 方式 C：从技能市场安装

搜索 `origin-automation` 或「Origin 科研绘图自动化」安装即可。
离线环境用方式 A。

---

## 3. 三步跑通

```bash
# 1) 体检。不启动 Origin，只查环境
python scripts/origin_kit.py doctor

# 2) 生成模板与示例数据
python scripts/origin_kit.py init --dir work

# 3) 出图
python scripts/origin_kit.py plot --data work/demo.csv --spec work/Fig1.spec \
    --out work/out --project paper1 --name Fig1
```

跑完在 `work/out/paper1/Fig1/` 下得到：

```text
Fig1.opju   主产物：可编辑工程（先落盘，导出失败也不丢）
Fig1.tif    投稿位图（600 dpi, RGB）
Fig1.pdf    矢量
Fig1.eps    矢量
Fig1.png    预览（300 dpi）
Fig1.spec   可编辑 spec，可直接改完复跑
Fig1.spec.json   这次用了什么数据、什么预设、什么 plot 编号
Fig1.qa.json     质量门禁报告
```

只要工程、不要图片：

```bash
python scripts/origin_kit.py plot --data data.xlsx --spec Fig1.spec \
    --out out --project paper1 --name Fig1 --opju-only
```

`work/out/paper1/_data/Fig1.data.csv` 是实际画进图的数据快照。
源 Excel 以后被覆盖也不影响复现。

---

## 3.5 数据不明确时会停下来问

轴、列、行范围、图型不明确时，工具**不会猜**：退出码 5，不启动 Origin、不出图。

会触发确认的情况：

- Excel 多个工作表，没指定 `--sheet`
- 首列表头为空/序号，或首列不是数值
- Y 列表头为空，或某列含文本
- 轴标题为空，或没有单位
- 没写 `plot`
- 出现 Mean/SD/备注等表尾行

三种处理方式：

```bash
# 终端逐项选择
python scripts/origin_kit.py plot ... --interactive

# 非交互：把选择写进 JSON
python scripts/origin_kit.py plot ... --answers answers.json

# 用户明确同意“用默认值”时
python scripts/origin_kit.py plot ... --accept-defaults
```

`answers.json` 示例：

```json
{"sheet": "Data2", "x_col": 2, "y_cols": "3,4",
 "x_title": "Concentration (nM)", "y_title": "Response (a.u.)",
 "plot": "line_symbol", "data_range": "drop"}
```

从 AI 调用时，先跑 `--dry-run --json`；返回 `needs_confirmation` 就把
`questions` 转成选择卡片问用户，拿到答案再出图。

---

## 4. spec 怎么写

一个纯文本文件，`键: 值`，`#` 后面是注释：

```text
x: Concentration (nM)
y: Fluorescence (a.u.)
plot: line_symbol
journal: nature
column: single
legend: true
```

只写需要的键即可。常用键：

| 键 | 取值 | 默认 |
|---|---|---|
| `x` / `y` | 轴标题，单位放括号内 | 空 |
| `plot` | `line` / `line_symbol` / `scatter` / `column` / `box` / `bar` | `line_symbol` |
| `journal` | `nature` / `acs` / `rsc` | `nature` |
| `column` | `single` / `1.5` / `double` | `single` |
| `height` | 毫米 | 按预设 |
| `legend` | `true` / `false` | `true` |
| `legend_pos` | `outside-top` / `top-right` / `top-left` / `bottom-right` / `bottom-left` | 3–4 系列为 `outside-top` |
| `logx` / `logy` | `true` / `false` | `false` |
| `xrange` / `yrange` | `0,100` | 自动 |
| `colors` | `wong` / `gray` | `wong` |
| `line_width` | 磅 | 1.0 |
| `symbol_size` | 点 | 5 |
| `font_axis` / `font_tick` / `font_legend` | 磅 | 7 |
| `font_family` | 字体名 | `Arial` |
| `formats` | `png,tif,pdf,eps` | 全套 |

完整说明与坑位：`references/spec_reference.md`。

也可以完全不写文件：

```bash
python scripts/origin_kit.py plot --data data.xlsx \
    --set "x=Time (min)" --set "y=Signal (a.u.)" --set plot=line_symbol \
    --out out --project paper1 --name Fig1
```

---

## 5. 三种用法

### 5.1 命令行

| 命令 | 用途 |
|---|---|
| `doctor` | 环境体检，不启动 Origin |
| `env` | 找装了依赖的 Python |
| `init` | 生成 spec / 批量清单 / 示例数据 |
| `plot` | 单图；`--dry-run` 只打印计划 |
| `batch` | 按 manifest 串行批量出图 |
| `verify` | 只核验已有 PNG/TIFF，不需要 Origin |

`plot` 常用参数：

```bash
python scripts/origin_kit.py plot \
    --data data.xlsx --sheet Sheet1 \
    --spec Fig1.spec \
    --out out --project paper1 --name Fig1 \
    --formats png,tif,pdf --dpi 600 \
    --dry-run          # 先看计划
    # --opju-only      # 只出可编辑 .opju，不导图片
    # --show           # 显示 Origin 窗口，调试用
    # --close          # 出图后关掉 Origin
    # --json           # 机器可读输出
```

### 5.2 批量

`batch.json`：

```json
{
  "out": "out",
  "project": "paper1",
  "defaults": {"journal": "nature", "column": "single"},
  "figures": [
    {"data": "fig1.csv", "name": "Fig1",
     "spec": {"x": "Time (min)", "y": "Signal (a.u.)", "plot": "line_symbol"}},
    {"data": "fig2.csv", "name": "Fig2",
     "spec": {"x": "Dose (mg/kg)", "y": "Tumor volume (mm3)", "plot": "column",
              "column": "1.5", "height": 70}}
  ]
}
```

```bash
python scripts/origin_kit.py batch --manifest batch.json
```

每张图独立工作簿，逐图断言曲线数与配色；首个失败默认停止，
加 `--continue-on-error` 继续跑后面的。

### 5.3 Python

```python
import sys
sys.path.insert(0, "scripts")
from origin_nature import NaturePlotter

p = NaturePlotter(visible=False)
try:
    info = p.figure(
        data="data.xlsx",
        spec="x: Concentration (nM)\ny: Response (a.u.)\nplot: line_symbol",
        out_root="out", project="paper1", name="Fig1",
    )
    assert info["qa"]["ok"], info["qa"]["checks"]
    print(info["files"], info["opju"])
finally:
    p.quit()
```

`info` 里除了路径，还有 `n_curves`、`colors_unique`、`width_mm`、
`geom`、`font_sizes`、`qa`（含每条检查的 `status/detail/fix`）。

---

## 6. 常见问题

**Q：Origin 已经开着，里面还有没存的工程，会丢吗？**
不会。3.3 默认**拒绝连接**已在运行的 Origin，命令会以退出码 3 停下。
先保存并关闭 Origin；确需复用加 `--reuse`（会新建工程，当前内容仍会丢）。
`--close` 只关闭本任务启动的实例，不会误关你开着的 Origin。

**Q：数据里有空值，会不会画错位？**
不会。3.3 把空值写成 NaN，保留行位置，图上表现为间隙；
快照 CSV 对应位置留空。每列至少要有 2 个有限值（散点 1 个），
NaN/Inf 会被拒绝。

**Q：报 `Dispatch 连不上`。**
看错误码：`拒绝访问` 是权限上下文不一致（Origin 与终端要以同一权限级别运行）；
`0x800401F3` 是 COM 未注册，用管理员 PowerShell 执行
`"<安装目录>\Origin64.exe" /regserver`；`0x80080005` 先手动启动一次 Origin。
也可以设 `ORIGIN_EXE` 环境变量。

**Q：导出的图总是上一张，或多次运行字节完全相同。**
上次的 Origin 进程卡死了。`taskkill /F /IM Origin64.exe`，再跑 `doctor`。

**Q：图被压成一条竖线。**
2.x 的典型故障。页面尺寸单位是 mil，图层尺寸是百分比，不能把毫米写进
`layer.width`。3.0 已修正；自己写 LabTalk 时注意。

**Q：图例只剩一行 / 被裁掉。**
Origin 默认图例 top 是负值，字号缩小后前几行跑到页面外。用
`legend.left/top`（mil）显式定位。3.0 的 `set_page`+`place_legend` 已处理。

**Q：Excel 里有公式，导入后图是空的。**
openpyxl 不计算公式。在 Excel 里「复制 → 选择性粘贴为值」，或先在
Python 里算好静态列。工具会检测并抛 `FormulaColumnError`。

**Q：中文标题乱码。**
图内中文需要中文字体，本版不自动切换。Nature 风格本来也不在图内放标题，
把标题写进图注即可。

**Q：为什么不用 matplotlib？**
需要 `.opju` 继续精修、需要 Origin 的模板与团队习惯、或图要交给只用
Origin 的合作者时，本工具更合适。纯 Python 环境用 matplotlib 更快。

更多排查：`references/troubleshooting.md`。

---

## 7. 边界

- 只支持实测过的六种图：折线、线+符号、散点（单系列）、分组柱、箱线、横向条图。
- 箱线图能出图、能删图例、能保证页面与文字，但箱体/须线/中位线的配色
  未逐项读回，QA 会给 `box_style` WARN，需人工看一眼。
- 不支持 3D、等高线、双 Y 轴、多面板拼版、拟合与统计检验。
- 不支持 macOS/Linux，不支持多实例并发。
- 不做中文字体自动切换。
- `.opju` 只能由 Origin 自己保存，本工具不会伪造。

---

## 8. 回归测试

```bash
# 21 个离线用例：路径、数据体检、优先级、非 RGB、错误 TIFF、空核验、歧义确认
python -m unittest discover -s tests -p "test_offline.py" -v

# 4 个 Origin 用例：缺失值对齐、短名激活、箱图图例删除、条图标题方向
# Origin 已在运行时整组跳过，避免清空你的工程
python -m unittest tests.test_runtime -v
```

## 9. 版本与许可

- 当前版本：**3.3.0**（2026-10-29）
- 变更记录：`CHANGELOG.md`
- 从 2.x 升级：`references/migration-2.x-to-3.0.md`
- 许可：MIT
- 作者：KWH

如果这个工具帮你省了时间，欢迎把出图时踩到的新坑补进
`references/troubleshooting.md`，下一个人会少走一次弯路。
