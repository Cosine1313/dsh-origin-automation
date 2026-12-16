# -*- coding: utf-8 -*-
"""
origin_presets.py —— 期刊图件预设与配色。

数据来源（2026-10-13 与 2026-10-21 两次核对官方作者指南）：
  Nature Portfolio formatting guide
  ACS Author Guidelines / Paragon Plus graphics prep
  RSC author guidelines
指南会改版，投稿前以目标期刊当前页面为准。

设计原则：预设只描述**可被代码直接使用**的量（栏宽、高度、dpi、字号、
线宽、符号大小、配色），不承载叙事。代码里不再散落魔法数字。
"""

from __future__ import annotations

MM_PER_INCH = 25.4

# Wong / Okabe-Ito 色盲友好八色（Wong B. Nature Methods 8, 441 (2011)）
WONG = [
    (230, 159, 0),    # orange
    (86, 180, 233),   # sky blue
    (0, 158, 115),    # bluish green
    (240, 228, 66),   # yellow
    (0, 114, 178),    # blue
    (213, 94, 0),     # vermillion
    (204, 121, 167),  # reddish purple
    (0, 0, 0),        # black
]
WONG_NAMES = ["orange", "sky blue", "bluish green", "yellow",
              "blue", "vermillion", "reddish purple", "black"]

# 灰度序列：黑白打印或单色期刊用
GRAY = [(0, 0, 0), (89, 89, 89), (140, 140, 140), (190, 190, 190)]

PALETTES = {
    "wong": WONG,
    "okabe_ito": WONG,
    "okabe": WONG,
    "colorblind": WONG,
    "colorblind_safe": WONG,
    "gray": GRAY,
    "grey": GRAY,
}

# Nature 明确不建议的视觉元素（出图后人工自查；代码只能保证不做其中一部分）
NATURE_FORBIDDEN = [
    "背景网格线", "阴影", "图案填充", "彩色文字",
    "红绿搭配", "彩虹色阶", "过度加框", "3D 立体柱状图", "截断的柱状图 Y 轴",
]

PRESETS = {
    "nature": {
        "label": "Nature 子刊",
        "source": "https://www.nature.com/nature-portfolio/for-authors/formatting-guide",
        "width_mm": {"single": 89.0, "1.5": 120.0, "double": 183.0},
        "height_mm": {"single": 60.0, "1.5": 70.0, "double": 80.0},
        "max_height_mm": 170.0,
        "dpi": {"raster": 300, "line": 600, "combo": 600},
        "font_family": "Arial",
        "font_pt": {"axis_title": 7.0, "tick": 7.0, "legend": 7.0, "panel": 8.0},
        "font_range_pt": (5.0, 8.0),
        "min_font_pt": 5.0,
        "line_width_pt": 1.0,
        "symbol_pt": 5.0,
        "palette": "wong",
        "allow_title": False,      # Nature 图内不放标题，标题归图注
    },
    "acs": {
        "label": "ACS 期刊",
        "source": "https://researcher-resources.acs.org/publish/author_guidelines",
        # 单栏 3.33 in = 84.6 mm；双栏 7 in = 177.8 mm
        "width_mm": {"single": 84.6, "1.5": 120.0, "double": 177.8},
        "height_mm": {"single": 60.0, "1.5": 70.0, "double": 80.0},
        "max_height_mm": 233.0,    # 9.167 in 含图注
        "dpi": {"raster": 300, "gray": 600, "line": 1200},
        "font_family": "Arial",
        "font_pt": {"axis_title": 7.0, "tick": 7.0, "legend": 7.0, "panel": 8.0},
        "font_range_pt": (4.5, 9.0),
        "min_font_pt": 4.5,
        "line_width_pt": 0.75,
        "symbol_pt": 5.0,
        "palette": "wong",
        "allow_title": False,
        "note": "线条图 1200 dpi；灰度 600 dpi；彩色 300 dpi。本工具默认按彩色出图。",
    },
    "rsc": {
        "label": "RSC 期刊",
        "source": "https://www.rsc.org/publishing/publish-with-us/publish-a-journal-article",
        "width_mm": {"single": 83.0, "1.5": 120.0, "double": 171.0},
        "height_mm": {"single": 60.0, "1.5": 70.0, "double": 80.0},
        "max_height_mm": 233.0,
        "dpi": {"raster": 600, "line": 600},
        "font_family": "Arial",
        "font_pt": {"axis_title": 7.0, "tick": 7.0, "legend": 7.0, "panel": 8.0},
        "font_range_pt": (7.0, 9.0),
        "min_font_pt": 7.0,
        "line_width_pt": 0.75,
        "symbol_pt": 5.0,
        "palette": "wong",
        "allow_title": False,
    },
}

DEFAULT_PRESET = "nature"
DEFAULT_COLUMN = "single"

_COLUMN_ALIAS = {
    "single": "single", "1": "single", "one": "single", "单栏": "single",
    "1.5": "1.5", "1_5": "1.5", "onehalf": "1.5", "1.5栏": "1.5",
    "double": "double", "2": "double", "two": "double", "双栏": "double",
}


def normalize_column(column):
    key = str(column).strip().lower()
    if key not in _COLUMN_ALIAS:
        raise ValueError(
            "未知栏宽 %r。可用：single（89/84.6/83 mm）、1.5（120 mm）、"
            "double（183/177.8/171 mm）" % column)
    return _COLUMN_ALIAS[key]


def get_preset(name=DEFAULT_PRESET):
    key = str(name).strip().lower()
    if key not in PRESETS:
        raise ValueError("未知期刊预设 %r。可用：%s"
                         % (name, "、".join(sorted(PRESETS))))
    return PRESETS[key]


def resolve(journal=DEFAULT_PRESET, column=DEFAULT_COLUMN,
            width_mm=None, height_mm=None, dpi=None):
    """把「期刊 + 栏宽」解析成一组具体出图参数。

    显式传入的 width_mm / height_mm / dpi 优先级最高。
    """
    p = get_preset(journal)
    col = normalize_column(column)
    w = float(width_mm) if width_mm else p["width_mm"][col]
    h = float(height_mm) if height_mm else p["height_mm"][col]
    if h > p["max_height_mm"]:
        raise ValueError("图高 %.1f mm 超过 %s 上限 %.1f mm"
                         % (h, p["label"], p["max_height_mm"]))
    if w < 40 or h < 30:
        raise ValueError("图幅过小（%.1f×%.1f mm），请检查 width/height" % (w, h))
    raster = int(p["dpi"].get("raster", 300))
    # dpi 参数只覆盖 TIFF/线条图；PNG 预览仍用预设的 raster dpi
    line = int(dpi) if dpi else int(p["dpi"].get("line", 600))
    return {
        "journal": journal,
        "preset_label": p["label"],
        "column": col,
        "width_mm": w,
        "height_mm": h,
        "dpi_raster": raster,
        "dpi_line": line,
        "font_family": p.get("font_family", "Arial"),
        "font_pt": dict(p["font_pt"]),
        "font_range_pt": tuple(p["font_range_pt"]),
        "line_width_pt": float(p["line_width_pt"]),
        "symbol_pt": float(p["symbol_pt"]),
        "palette": p["palette"],
        "allow_title": bool(p["allow_title"]),
        "source": p["source"],
    }


def palette(name="wong"):
    key = str(name).strip().lower().replace("-", "_")
    if key not in PALETTES:
        raise ValueError("未知配色 %r。可用：%s"
                         % (name, "、".join(sorted(PALETTES))))
    return list(PALETTES[key])
