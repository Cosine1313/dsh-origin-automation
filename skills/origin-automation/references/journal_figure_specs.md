# 期刊图件规格对照（Nature / ACS / RSC）

数据于 2026-10-13 与 2026-10-21 两次核对自各出版商官方作者指南。
期刊指南会改版，**投稿前以目标期刊当前的 Guide to Authors 原文为准**。

本工具的预设（`origin_presets.PRESETS`）只取其中可被代码直接使用的量：
栏宽、高度上限、dpi、字号、线宽、符号大小、配色。

## 一、Nature 子刊

来源：<https://www.nature.com/nature-portfolio/for-authors/formatting-guide>

| 项 | 要求 | 工具预设 |
|---|---|---|
| 栏宽 | 单栏 89 mm；1.5 栏 120 mm；双栏 183 mm | 一致 |
| 最大高度 | 170 mm | 一致，超过直接报错 |
| 分辨率 | 位图 ≥300 dpi；线条图/矢量 600 dpi | PNG 300，TIFF 600 |
| 色彩空间 | RGB（不是 CMYK） | 导出后门禁检查 |
| 格式 | TIFF / EPS / PDF；不用 JPEG | 默认出这四种 + PNG 预览 |
| 字体 | Helvetica 或 Arial，5–7 pt | Arial，7 pt |
| 面板字母 | 8 pt 粗体小写 a, b, c | 未自动加，需在 Origin 里加 |
| 坐标轴 | 有轴线与刻度；单位放括号内 | 门禁会检查单位括号 |
| 避免 | 背景网格、阴影、图案填充、彩色文字、红绿搭配、彩虹色阶、过度加框、3D 立体柱、截断 Y 轴 | 默认无网格、Wong 配色 |

默认高度：单栏 60 mm、1.5 栏 70 mm、双栏 80 mm。可用 `height:` 改。

## 二、ACS 期刊

来源：ACS Author Guidelines（Appendix 2 Preparing Graphics）
<https://researcher-resources.acs.org/publish/author_guidelines>

| 项 | 要求 | 工具预设 |
|---|---|---|
| 尺寸 | 单栏至多 240 pt（3.33 in ≈ 84.6 mm）；双栏 300–504 pt（4.167–7 in ≈ 177.8 mm）；含图注最大深度 660 pt（9.167 in ≈ 233 mm） | 84.6 / 177.8 mm |
| 分辨率 | 黑白线条 1200 dpi；灰度 600 dpi；彩色 300 dpi | PNG 300；TIFF 默认 1200 |
| 字号 | 最终尺寸下不小于 4.5 pt | 7 pt |
| 字体 | Helvetica 或 Arial | Arial |
| 线宽 | 不小于 0.5 pt | 0.75 pt |
| 色彩 | 不要只靠颜色传达信息 | Wong + 符号形状区分 |
| 格式 | TIFF / EPS / PDF | 默认四种 |

**注意**：ACS 线条图要求 1200 dpi。本工具 ACS 预设的 TIFF 默认就是 1200 dpi；
若只是彩色位图、想减小体积，可在 spec 写 `dpi: 600` 或在 CLI 传 `--dpi 600`。

```bash
# 默认已是 1200；下面仅演示显式指定
--dpi 1200
```

84.6 mm @1200 dpi ≈ 3997 px 宽，一张图 TIFF 约 5–15 MB，属正常。

## 三、RSC 期刊

来源：<https://www.rsc.org/publishing/publish-with-us/publish-a-journal-article>

| 项 | 要求 | 工具预设 |
|---|---|---|
| 尺寸 | 单栏 8.3 cm；双栏 17.1 cm；最长 23.3 cm | 83 / 171 mm |
| 分辨率 | TIFF ≥600 dpi（接受 EPS/PDF） | PNG 600，TIFF 600 |
| 字号 | 图注与原子标签 Arial/Helvetica 7 pt | 7 pt |
| 色彩 | 彩色免费 | Wong |
| 格式 | TIFF / EPS / PDF | 默认四种 |
| 化学结构 | 键长 0.43 cm（12.2 pt），键宽 0.016 cm（0.5 pt） | 不涉及 |

## 四、三刊怎么选栏目

| 图在版面上的位置 | `column` | Nature | ACS | RSC |
|---|---|---|---|---|
| 单栏 | `single` | 89 mm | 84.6 mm | 83 mm |
| 一点五栏 | `1.5` | 120 mm | 120 mm | 120 mm |
| 通栏 | `double` | 183 mm | 177.8 mm | 171 mm |

同一套图要同时满足多刊时，取较窄的宽度做（单栏 83 mm、双栏 171 mm 最稳），
排版放大不会糊，缩小时字号仍在范围内。

## 五、投稿前图件检查单

- [ ] 宽度匹配目标期刊单/双栏，高度不超上限
- [ ] 分辨率达标：Nature 位图 ≥300 / 线条 ≥600；ACS 彩图 300 / 灰度 600 / 线条 1200；RSC ≥600
- [ ] 字体 Arial 或 Helvetica；最终字号不小于期刊下限
- [ ] 线宽不小于 0.5 pt；符号可辨
- [ ] 轴标题带单位括号
- [ ] 无背景网格、无 3D 柱、无截断 Y 轴
- [ ] 面板字母连续（a, b, c…），字体一致
- [ ] 色盲友好配色；不只靠颜色传达信息
- [ ] 矢量优先（PDF/EPS）；位图不用 JPEG
- [ ] 图注脱离正文可读；正文每个图都被引用
- [ ] 保留 `.opju` 与 `spec.json`，退修改图有据可依
- [ ] 中文标签已改英文（或确认字体可用）

## 六、工具门禁与期刊要求的对应

| 门禁项 | 对应要求 |
|---|---|
| `page_width` / `png_width_px` | 栏宽与像素宽 |
| `tif_dpi` | 位图分辨率 |
| `png_rgb` / `tif_rgb` | RGB 色彩空间 |
| `font_range` | 字号区间 |
| `axis_x_unit` / `axis_y_unit` | 单位括号 |
| `legend_inside` | 图例不被裁 |
| `png_not_blank` | 图不是空的 |

门禁只覆盖**可测量**的部分。面板字母、图注、色彩语义这些需要人看，
不要因为门禁 PASS 就跳过人工复核。
