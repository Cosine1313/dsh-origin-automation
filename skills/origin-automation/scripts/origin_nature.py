# -*- coding: utf-8 -*-
"""
origin_nature.py —— 数据驱动出图 + 期刊版式 + 交付前质量核验。

在 origin_plot.OriginPlotter 之上提供三层：
  1. 数据驱动：Excel/CSV + 一段描述性 spec 直接出图
  2. 期刊版式：Nature / ACS / RSC 预设，Wong 色盲友好配色
  3. 质量门禁：页面几何、字号、轴标题、像素宽、dpi、RGB、空白、配色唯一性

用法::

    from origin_nature import NaturePlotter
    p = NaturePlotter(visible=False)
    try:
        info = p.figure(
            data="data.xlsx",
            spec="x: Concentration (nM)\\ny: Fluorescence (a.u.)\\nplot: line_symbol",
            out_root="out", project="paper1", name="Fig1",
        )
        print(info["files"], info["qa"]["ok"])
    finally:
        p.quit()
"""

from __future__ import annotations

import csv
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import origin_config as cfg
import origin_confirm as confirm
import origin_presets as presets
from origin_plot import (  # noqa: E402
    OriginPlotter, PlotFailed, PLOT_BY_NAME,
    PLOT_LINE, PLOT_LINE_SYMBOL, PLOT_SCATTER, PLOT_COLUMN,
    PLOT_BOX, PLOT_BAR_H, PLOT_AREA, PLOT_STACK_COLUMN,
)

MM_PER_INCH = 25.4
WONG = presets.WONG
WONG_HEX = ["#%02x%02x%02x" % c for c in WONG]
WONG_NAMES = presets.WONG_NAMES
NATURE_FORBIDDEN = presets.NATURE_FORBIDDEN


class FormulaColumnError(ValueError):
    """Excel 含公式列且未被静态值替换。"""


# ---------------------------------------------------------------------------
# 数据读取
# ---------------------------------------------------------------------------

def read_table(path, allow_formula=False, sheet=None):
    """读 Excel/CSV，返回 (headers, rows, meta)。

    meta["formula_cols"] : 检出公式的列序号（1-based）
    meta["static"]       : False 表示存在公式列、数据不可信
    meta["sheet"]        : 实际读取的工作表名
    """
    path = os.path.abspath(path)
    ext = os.path.splitext(path)[1].lower()
    meta = {"formula_cols": [], "static": True, "source": path, "sheet": ""}
    if ext in (".xlsx", ".xlsm"):
        try:
            import openpyxl
        except ImportError:
            raise RuntimeError("读取 Excel 需要 openpyxl：pip install openpyxl")
        wb_f = openpyxl.load_workbook(path, data_only=False)
        wb = openpyxl.load_workbook(path, data_only=True)
        if sheet:
            if sheet not in wb.sheetnames:
                raise ValueError("工作表 %r 不存在。可用：%s"
                                 % (sheet, "、".join(wb.sheetnames)))
            ws_f, ws = wb_f[sheet], wb[sheet]
        else:
            ws_f, ws = wb_f.active, wb.active
        meta["sheet"] = ws.title

        fcols = set()
        for row in ws_f.iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value.startswith("="):
                    fcols.add(c.column)
        if fcols:
            meta["formula_cols"] = sorted(fcols)
            meta["static"] = False

        grid = [list(r) for r in ws.iter_rows(values_only=True)]
        grid = [r for r in grid
                if any(v is not None and str(v).strip() != "" for v in r)]
        if not grid:
            raise ValueError("Excel 中无有效数据：%s" % path)
        header = [str(v).strip() if v is not None else "C%d" % (i + 1)
                  for i, v in enumerate(grid[0])]
        body = grid[1:]
        try:
            wb_f.close()
            wb.close()
        except Exception:
            pass
    elif ext == ".xls":
        raise ValueError(
            "不支持老式 .xls：请另存为 .xlsx，或先导出 CSV。"
            "openpyxl 读不了 .xls，旧版脚本声称支持但实际会失败。")
    elif ext in (".csv", ".txt", ".tsv"):
        delim = "\t" if ext == ".tsv" else None
        with open(path, "r", encoding="utf-8-sig", newline="") as f:
            sample = f.read(4096)
            f.seek(0)
            if delim is None:
                try:
                    delim = csv.Sniffer().sniff(
                        sample, delimiters=",;\t").delimiter
                except Exception:
                    delim = ","
            rows = [r for r in csv.reader(f, delimiter=delim)
                    if any(str(c).strip() for c in r)]
        if not rows:
            raise ValueError("CSV 为空：%s" % path)
        header = [str(v).strip() or "C%d" % (i + 1)
                  for i, v in enumerate(rows[0])]
        body = rows[1:]
        meta["source"] = "%s (delim=%r)" % (path, delim)
    else:
        raise ValueError("不支持的输入格式：%s。支持 .xlsx/.xlsm/.csv/.tsv/.txt" % path)

    def num(x):
        if x is None or (isinstance(x, str) and x.strip() == ""):
            return None
        if isinstance(x, str) and x.startswith("="):
            return None
        try:
            return float(x)
        except (TypeError, ValueError):
            return None

    clean, dropped, row_numbers, text_cells = [], 0, [], []
    text_counts = [0] * len(header)
    for idx, row in enumerate(body, start=2):
        vals = [num(v) for v in row]
        if any(v is not None for v in vals):
            clean.append(vals)
            row_numbers.append(idx)
            texts, text_cols = [], []
            for j, (v, n) in enumerate(zip(row, vals)):
                if (n is None and v is not None and str(v).strip()
                        and not str(v).startswith("=")):
                    texts.append(str(v).strip())
                    text_cols.append(j + 1)
                    if j < len(text_counts):
                        text_counts[j] += 1
            if texts:
                text_cells.append({"row": idx, "values": texts[:4],
                                   "cols": text_cols})
        else:
            dropped += 1
    if not clean:
        raise ValueError("解析后无有效数值行：%s" % path)

    missing = []
    for j in range(len(header)):
        cnt = sum(1 for r in clean if j >= len(r) or r[j] is None)
        if cnt:
            missing.append({"col": j + 1, "name": header[j], "count": cnt})
    meta["dropped_rows"] = dropped
    meta["n_rows"] = len(clean)
    meta["row_numbers"] = row_numbers
    meta["missing_cells"] = missing
    meta["text_cells"] = text_cells
    meta["text_counts"] = text_counts
    if meta["formula_cols"] and not allow_formula:
        raise FormulaColumnError(
            "第 %s 列是 Excel 公式列（openpyxl 不计算公式，读回公式字符串）。\n"
            "直接送进 Origin 会画出空白图，且 DataPlots.Count 正常、极难察觉。\n"
            "两种修法：① Excel 里「复制 → 选择性粘贴为值」；"
            "② 传 allow_formula=True 跳过检查（不推荐）。"
            % meta["formula_cols"])
    return header, clean, meta


def validate_data(headers, rows, spec=None):
    """画图前的数据体检。返回 errors / warnings / stats。

    缺失值不再报错：写入时用 NaN 保留行位置。但每列/每系列必须有足够
    有限数值点，否则拒绝出图。
    """
    import math
    spec = spec or {}
    errors, warnings = [], []
    stats = {"n_rows": len(rows), "columns": []}
    if not rows:
        errors.append("没有数据行")
        return {"errors": errors, "warnings": warnings, "stats": stats}
    ncol = len(headers)
    if ncol < 2:
        errors.append("至少需要 X 列 + 1 个 Y 列，实际只有 %d 列" % ncol)
        return {"errors": errors, "warnings": warnings, "stats": stats}

    plot = str(spec.get("plot", "")).lower()
    is_box = plot == "box"
    is_scatter = plot == "scatter"
    is_line = plot in ("line", "line_symbol", "line_clean", "line+symbol")
    need = 1 if is_scatter else 2

    # 逐列统计有限值/缺失值/非法值
    cols = []
    for j in range(ncol):
        name = headers[j] if j < len(headers) else "C%d" % (j + 1)
        finite, missing, bad = [], 0, []
        for i, r in enumerate(rows):
            v = r[j] if j < len(r) else None
            if v is None or (isinstance(v, str) and not v.strip()):
                missing += 1
                continue
            try:
                f = float(v)
            except (TypeError, ValueError):
                bad.append((i + 1, v))
                continue
            if not math.isfinite(f):
                bad.append((i + 1, v))
                continue
            finite.append(f)
        cols.append({"name": name, "finite": finite,
                     "missing": missing, "bad": bad, "index": j + 1})
        stats["columns"].append({"name": name, "finite": len(finite),
                                 "missing": missing, "bad": len(bad)})
        if bad:
            errors.append("列「%s」有非有限数值：%s"
                          % (name, "、".join("行%d=%r" % b for b in bad[:3])))
        if missing:
            warnings.append("列「%s」有 %d 个空值，图中按缺失处理（保留行位置）"
                            % (name, missing))

    xcol = cols[0]
    if not is_box:
        if len(xcol["finite"]) < need:
            errors.append("X 列「%s」有效数值 %d 个，至少需要 %d 个"
                          % (xcol["name"], len(xcol["finite"]), need))
        if is_line and len(xcol["finite"]) >= 2:
            if len(set(xcol["finite"])) < len(xcol["finite"]):
                warnings.append("X 列有重复值，折线可能来回折返")
            diffs = [b - a for a, b in zip(xcol["finite"], xcol["finite"][1:])]
            if any(d > 0 for d in diffs) and any(d < 0 for d in diffs):
                warnings.append("X 列非单调，折线图会出现回折；散点图可忽略")

    for c in cols[1:]:
        if len(c["finite"]) < need:
            errors.append("Y 列「%s」有效数值 %d 个，至少需要 %d 个"
                          % (c["name"], len(c["finite"]), need))
        elif len(set(c["finite"])) == 1:
            warnings.append("Y 列「%s」所有值相同，图上是一条水平线" % c["name"])

    if spec.get("logx") and any(v <= 0 for v in xcol["finite"]):
        errors.append("X 轴设为对数，但存在 ≤0 的值")
    if spec.get("logy"):
        for c in cols[1:]:
            if any(v <= 0 for v in c["finite"]):
                errors.append("Y 轴设为对数，但「%s」列存在 ≤0 的值" % c["name"])
                break
    return {"errors": errors, "warnings": warnings, "stats": stats}


# ---------------------------------------------------------------------------
# spec 解析
# ---------------------------------------------------------------------------

_SPEC_BOOL = ("logx", "logy", "legend", "grid", "drop_suspect", "accept_unitless")
_SPEC_NUM = ("line_width", "symbol_size", "font_axis", "font_tick", "font_legend")

_DEFAULT_SPEC = {
    "title": "", "x": "", "y": "",
    "sheet": "", "x_col": "", "y_cols": "", "drop_suspect": False,
    "accept_unitless": False,
    "series": "", "plot": "line_symbol",
    "logx": False, "logy": False,
    "width": "", "height": "",
    "journal": "nature", "column": "single",
    "colors": "wong",
    "legend": True, "grid": False,
    "legend_pos": "",
    "xrange": "", "yrange": "",
    "line_width": "", "symbol_size": "",
    "font_axis": "", "font_tick": "", "font_legend": "",
    "font_family": "Arial",
    "dpi": "", "formats": "",
}

_ALIAS = {
    "kind": "plot", "plottype": "plot", "type": "plot",
    "xlabel": "x", "ylabel": "y", "xtitle": "x", "ytitle": "y",
    "palette": "colors", "theme": "colors",
    "figure_width": "width", "figure_height": "height",
    "colwidth": "column", "column_width": "column",
    "linestyle": "plot",
}


def parse_spec(text):
    """解析 `键: 值`。未知键**不再静默忽略**，会放进 spec["_unknown"]。"""
    spec = dict(_DEFAULT_SPEC)
    spec["_unknown"] = []
    spec["_provided"] = []
    if not text:
        return spec
    if isinstance(text, dict):
        raw = text.items()
    else:
        raw = []
        for line in str(text).splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            m = re.match(r"^([A-Za-z_]+)\s*[:：=]\s*(.*)$", s)
            if m:
                raw.append((m.group(1), m.group(2)))
            else:
                spec["_unknown"].append(s)
    for k, v in raw:
        k = str(k).strip().lower()
        k = _ALIAS.get(k, k)
        if isinstance(v, str):
            # 去掉行尾注释：`journal: nature  # 可选 acs/rsc`
            v = re.sub(r"\s+#.*$", "", v).strip()
        if k not in spec:
            spec["_unknown"].append("%s: %s" % (k, v))
            continue
        if k in _SPEC_BOOL:
            spec[k] = str(v).lower() in ("1", "true", "yes", "y", "on", "是")
        elif k == "plot":
            spec[k] = str(v).lower().replace("-", "_").replace(" ", "_")
        else:
            spec[k] = v
        spec["_provided"].append(k)
    return spec


def _to_float(v, default=None):
    try:
        return float(str(v).strip())
    except Exception:
        return default


def _require_number(value, key):
    """spec 里的数值键：非空但解析失败必须报错，不能静默回默认。"""
    s = str(value).strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        raise ValueError("%s 必须是数字，实际 %r" % (key, value))


def _parse_range(value, key):
    s = str(value or "").strip()
    if not s:
        return None
    parts = re.split(r"[,~ ]+", s)
    if len(parts) != 2:
        raise ValueError("%s 需要两个数（如 0,100），实际 %r" % (key, value))
    try:
        lo, hi = float(parts[0]), float(parts[1])
    except ValueError:
        raise ValueError("%s 含非数字：%r" % (key, value))
    if lo >= hi:
        raise ValueError("%s 下限必须小于上限：%r" % (key, value))
    return lo, hi


def _resolve_col(token, headers):
    if isinstance(token, int):
        idx = token - 1
    else:
        s = str(token).strip()
        if s.isdigit():
            idx = int(s) - 1
        else:
            matches = [i for i, h in enumerate(headers)
                       if str(h).strip().lower() == s.lower()]
            if not matches:
                raise ValueError("找不到列：%r。可用：%s"
                                 % (token, "、".join(map(str, headers))))
            idx = matches[0]
    if not (0 <= idx < len(headers)):
        raise ValueError("列号越界：%r（共 %d 列）" % (token, len(headers)))
    return idx


def _select_data(headers, rows, meta, sp, defaults):
    """按 x_col / y_cols / drop_suspect 选列选行。"""
    provided = set(sp.get("_provided") or [])
    x_token = str(sp.get("x_col") or defaults.get("x_col") or "1").strip()
    y_token = sp.get("y_cols") or defaults.get("y_cols") or []
    drop = sp.get("drop_suspect") is True

    if x_token == "__row__":
        x_idx = None
        x_header = "Row"
    else:
        x_idx = _resolve_col(x_token, headers)
        x_header = headers[x_idx]

    if isinstance(y_token, str):
        s = y_token.strip()
        if s.lower() in ("numeric", "all", ""):
            y_idx = [j for j in range(len(headers)) if j != x_idx and any(
                r[j] is not None for r in rows)]
        else:
            y_idx = [_resolve_col(t, headers) for t in re.split(r"[,; ]+", s) if t]
    elif isinstance(y_token, (list, tuple)):
        y_idx = [_resolve_col(t, headers) for t in y_token]
    else:
        y_idx = []
    y_idx = [j for j in y_idx if j != x_idx]
    if not y_idx:
        raise ValueError("没有选择任何 Y 列")

    # 只删「Y 列含非数值文本」或「表尾统计」的行。首列放分类标签
    # （Control / Drug-1 …）而 Y 列是正常数值的行是数据行，不能删。
    if drop and meta.get("text_cells"):
        bad = confirm.droppable_rows(meta, y_cols=[j + 1 for j in y_idx])
        if bad:
            keep = [i for i, rn in enumerate(meta.get("row_numbers") or [])
                    if rn not in bad]
            if not keep:
                raise ValueError(
                    "drop_suspect 会删掉全部 %d 行。请把 data_range 设为 "
                    "include，或换一列作 Y。" % len(rows))
            rows = [rows[i] for i in keep]
            if meta.get("row_numbers"):
                meta["row_numbers"] = [meta["row_numbers"][i] for i in keep]
            meta["dropped_text_rows"] = sorted(bad)

    new_headers = [x_header] + [headers[j] for j in y_idx]
    new_rows = []
    for i, r in enumerate(rows):
        xv = (i + 1) if x_idx is None else (r[x_idx] if x_idx < len(r) else None)
        new_rows.append([xv] + [r[j] if j < len(r) else None for j in y_idx])
    meta["selected_x"] = x_header
    meta["selected_y"] = [headers[j] for j in y_idx]
    meta["n_rows"] = len(new_rows)
    return new_headers, new_rows, meta


def prepare_job(data, spec, out_root, project, name, *,
                sheet=None, allow_formula=False, journal=None, column=None,
                width_mm=None, height_mm=None, dpi=None, formats=None):
    """把数据 + spec + 显式参数解析成唯一执行计划。

    dry-run / plot / batch 都走这里，保证「计划」与「执行」一致。
    优先级：显式参数 > spec > 期刊预设。
    信息不明确（表、轴、列、行范围、图型）时抛 NeedsConfirmation，
    不猜、不出图。
    """
    sp = parse_spec(spec)
    sheet = sheet or str(sp.get("sheet") or "").strip() or None

    # 多工作表且未指定：先问，不读活动表
    if isinstance(data, str):
        sheets = confirm.list_sheets(data)
        if len(sheets) > 1 and not sheet:
            raise confirm.NeedsConfirmation(
                [confirm.sheet_question(sheets)],
                {"sheet": sheets[0]}, "sheet")

    # 数据
    meta = {}
    if isinstance(data, str):
        if not os.path.isfile(data):
            raise ValueError("找不到数据文件：%s" % os.path.abspath(data))
        headers, rows, meta = read_table(data, allow_formula=allow_formula,
                                         sheet=sheet)
    elif isinstance(data, tuple) and len(data) == 2:
        headers = [str(h) for h in data[0]]
        rows = [list(r) for r in data[1]]
        meta = {"static": True, "source": "inline-tuple", "n_rows": len(rows)}
    elif isinstance(data, dict):
        headers = [str(h) for h in data["headers"]]
        rows = [list(r) for r in data["rows"]]
        meta = {"static": True, "source": "inline-dict", "n_rows": len(rows)}
    else:
        rows = [list(r) for r in data]
        headers = ["C%d" % (i + 1) for i in range(len(rows[0]))]
        meta = {"static": True, "source": "inline-list", "n_rows": len(rows)}

    # 数据歧义门禁：表/轴/列/行范围/图型不明确就先问
    questions, defaults = confirm.detect(headers, rows, meta, sp)
    if questions:
        raise confirm.NeedsConfirmation(questions, defaults, "data")
    headers, rows, meta = _select_data(headers, rows, meta, sp, defaults)

    if not cfg.NAME_RE.match(str(name)):
        raise ValueError(
            "fig_id 非法：%r。须以字母开头，仅含字母数字下划线连字符，长度 1-40"
            "（例：Fig1、Fig2b、FigS3）。禁止空格与中文。" % name)
    cfg.validate_project_name(str(project))
    paths = cfg.output_paths(out_root, project, name)

    ncol = len(headers)
    nseries = ncol - 1
    if nseries < 1:
        raise ValueError("至少需要 X 列 + 1 个 Y 列，实际只有 %d 列" % ncol)

    # 图型
    plot_key = str(sp.get("plot") or "line_symbol").lower()
    if plot_key not in PLOT_BY_NAME:
        raise ValueError("不支持的 plot=%r；可用：%s"
                         % (plot_key, "、".join(sorted(PLOT_BY_NAME))))
    plot_code = PLOT_BY_NAME[plot_key]
    if nseries > 1 and plot_code in (PLOT_SCATTER, PLOT_AREA):
        raise ValueError("plot=%s 在多系列下共用颜色，无法逐条区分；"
                         "多系列折线请用 line_symbol" % plot_key)

    # 数值字段
    w_raw = str(sp.get("width") or "").strip()
    w_alias = w_raw.lower() in ("single", "1.5", "double")
    w_num = None if (w_alias or not w_raw) else _require_number(w_raw, "width")
    h_num = _require_number(sp.get("height"), "height")
    dpi_num = _require_number(sp.get("dpi"), "dpi")
    for k in ("line_width", "symbol_size", "font_axis", "font_tick", "font_legend"):
        v = _require_number(sp.get(k), k)
        if v is not None and v <= 0:
            raise ValueError("%s 必须大于 0" % k)
    if dpi_num is not None and not (72 <= dpi_num <= 2400):
        raise ValueError("dpi 必须在 72–2400，实际 %s" % dpi_num)

    # 期刊/栏宽/尺寸
    if column is None:
        column = sp.get("column") or presets.DEFAULT_COLUMN
    if w_num is not None:
        width_mm = w_num
    elif w_alias:
        column = w_raw.lower()
    if h_num is not None:
        height_mm = h_num
    journal = journal or sp.get("journal") or presets.DEFAULT_PRESET
    p = presets.resolve(journal, column, width_mm=width_mm,
                        height_mm=height_mm,
                        dpi=dpi if dpi is not None else dpi_num)

    # 轴范围
    xr = _parse_range(sp.get("xrange"), "xrange")
    yr = _parse_range(sp.get("yrange"), "yrange")
    if xr and sp.get("logx") and xr[0] <= 0:
        raise ValueError("对数 X 轴的 xrange 下限必须 > 0")
    if yr and sp.get("logy") and yr[0] <= 0:
        raise ValueError("对数 Y 轴的 yrange 下限必须 > 0")
    if xr:
        sp["xrange"] = "%.10g,%.10g" % xr
    if yr:
        sp["yrange"] = "%.10g,%.10g" % yr

    # 配色与系列数
    try:
        colors = presets.palette(sp.get("colors") or p["palette"])
    except ValueError as e:
        raise ValueError(str(e))
    if len(colors) < nseries:
        raise ValueError(
            "配色 %r 只有 %d 色，无法区分 %d 个系列。换 wong（8 色）或减少系列。"
            % (sp.get("colors"), len(colors), nseries))

    # 数据体检
    dv = validate_data(headers, rows, sp)
    if dv["errors"]:
        raise ValueError("数据校验未通过：\n- " + "\n- ".join(dv["errors"]))

    # 输出格式
    if isinstance(formats, str):
        formats = tuple(x.strip().lower() for x in formats.split(",") if x.strip())
    if dpi == 0:
        dpi = None
    fmts = formats
    if fmts is None and str(sp.get("formats") or "").strip():
        fmts = tuple(x.strip().lower() for x in str(sp["formats"]).split(",")
                     if x.strip())
    if fmts is None:
        fmts = ("png", "tif", "pdf", "eps")
    allowed = {"png", "tif", "tiff", "pdf", "eps", "svg", "opju"}
    bad = [f for f in fmts if f not in allowed]
    if bad:
        raise ValueError("不支持的输出格式：%s；可用：%s"
                         % (bad, "、".join(sorted(allowed))))
    if not fmts:
        raise ValueError("至少需要一种输出格式")

    return {
        "headers": headers, "rows": rows, "meta": meta,
        "n_series": nseries, "plot_key": plot_key, "plot_code": plot_code,
        "spec": sp, "preset": p, "journal": journal,
        "column": p["column"], "width_mm": p["width_mm"],
        "height_mm": p["height_mm"], "dpi_raster": p["dpi_raster"],
        "dpi_line": p["dpi_line"], "formats": tuple(fmts),
        "image_formats": tuple(f for f in fmts if f != "opju"),
        "opju_only": tuple(fmts) == ("opju",),
        "colors": colors, "paths": paths, "data_checks": dv,
        "xrange": xr, "yrange": yr,
    }


# ---------------------------------------------------------------------------
# 绘图器
# ---------------------------------------------------------------------------

class NaturePlotter(OriginPlotter):

    @staticmethod
    def palette(name="wong"):
        return presets.palette(name)

    # -- 兼容 2.x 的版式入口 ----------------------------------------------
    def apply_nature_style(self, width="single", colors=None, grid=False,
                           legend=True, height_mm=None):
        """2.x 兼容壳。内部改为 set_page + 字号 + 配色 + 图例定位。

        注意：2.x 这里会写 `layer.width`（单位是百分比），是错的；
        3.0 不再使用该方法，直接调 set_page()。
        """
        col = width if str(width).lower() in ("single", "1.5", "double") else "single"
        width_mm = None
        if str(width).lower() not in ("single", "1.5", "double"):
            width_mm = _to_float(width)
        p = presets.resolve("nature", col, width_mm=width_mm,
                            height_mm=height_mm)
        self.set_page(p["width_mm"], p["height_mm"])
        sizes = self.set_text_sizes(p["font_pt"]["axis_title"],
                                    p["font_pt"]["tick"],
                                    p["font_pt"]["legend"], legend=legend)
        self.set_font(p.get("font_family", "Arial"))
        if legend:
            self.place_legend()
        self.set_curve_colors(colors or WONG,
                              line_width=p["line_width_pt"],
                              symbol_size=p["symbol_pt"])
        return sizes

    # -- 主流程 -----------------------------------------------------------
    def figure(self, data, spec, out_root, project, name,
               dpi=None, title=None, formats=None,
               save_project=True, allow_formula=False, new_project=True,
               sheet=None, legend_pos=None, journal=None, column=None,
               width_mm=None, height_mm=None):
        """数据 + spec -> 期刊图件全套 + 质量报告。

        返回 dict：n_curves / color_ok / files / opju / qa / geom / ...
        """
        job = prepare_job(
            data, spec, out_root, project, name,
            sheet=sheet, allow_formula=allow_formula,
            journal=journal, column=column,
            width_mm=width_mm, height_mm=height_mm,
            dpi=dpi, formats=formats)
        sp = job["spec"]
        p = job["preset"]
        headers, rows, meta = job["headers"], job["rows"], job["meta"]
        nseries = job["n_series"]
        kind, ncol = job["plot_code"], len(headers)
        ncol = len(headers)

        # 1) 建工程 + 独立工作簿（用返回的短名，不能用长名激活）
        if new_project:
            self.new_project()
        book = self.new_workbook("B_%s" % name)
        self.write_table(headers, rows, book=book)
        self.set_col_types(["X"] + ["Y"] * nseries, book=book)
        n = self.plot_multi(list(range(2, ncol + 1)), kind=kind,
                            book=book, expect=nseries)

        # 2) 轴标题 / 标题 / 对数 / 范围
        has_title = bool(title or sp["title"])
        if sp["x"]:
            self.set_axis_titles(x=sp["x"])
        if sp["y"]:
            self.set_axis_titles(y=sp["y"])
        if kind == PLOT_BAR_H:
            # 横向条图的轴标题默认会竖排并超出页面，强制水平
            self.set_axis_rotation(0, 0)
        if has_title:
            self.run('label -t "%s";' % str(title or sp["title"]).replace('"', "'"))
        if sp["logx"]:
            self.run("layer.x.type = 2;")
        if sp["logy"]:
            self.run("layer.y.type = 2;")
        if job["xrange"]:
            self.run("layer.x.from = %s; layer.x.to = %s;" % job["xrange"])
        if job["yrange"]:
            self.run("layer.y.from = %s; layer.y.to = %s;" % job["yrange"])

        # 3) 字号与字体
        fa = _to_float(sp.get("font_axis")) or p["font_pt"]["axis_title"]
        ft = _to_float(sp.get("font_tick")) or p["font_pt"]["tick"]
        fl = _to_float(sp.get("font_legend")) or p["font_pt"]["legend"]
        sizes = None
        family = str(sp.get("font_family") or p.get("font_family") or "Arial")
        font_rep = self.set_font(family)
        sizes = self.set_text_sizes(fa, ft, fl, legend=bool(sp["legend"]))

        # 4) 页面几何。图例放图外时先量高度，再决定上边距。
        legend_on = bool(sp["legend"])
        pos = legend_pos or sp.get("legend_pos") or (
            "outside-top" if (legend_on and nseries <= 4) else "top-right")
        base_top = 7.0 if has_title else 2.0
        geom = self.set_page(p["width_mm"], p["height_mm"],
                             margins_mm={"top": base_top})
        legend_box = {}
        if legend_on:
            probe = self.place_legend("top-right")
            if pos == "outside-top":
                need = (probe.get("height_mil", 0) / cfg.MILS_PER_MM) + 4.0
                if need + (5.0 if has_title else 0.0) > p["height_mm"] * 0.35:
                    # 页面太矮，图外图例会挤扁绘图区，退回图内右上
                    pos = "top-right"
                else:
                    top_mm = max(base_top, need + (5.0 if has_title else 0.0))
                    geom = self.set_page(p["width_mm"], p["height_mm"],
                                         margins_mm={"top": top_mm})
                    legend_box = self.place_legend("outside-top", top_mm=1.2)
            if pos != "outside-top":
                legend_box = self.place_legend(pos)
        if has_title:
            self.format_title(fa, left_mm=12.0, top_mm=1.2)

        # 5) 逐条配色 + 线宽 + 符号
        lw = _to_float(sp.get("line_width")) or p["line_width_pt"]
        sy = _to_float(sp.get("symbol_size")) or p["symbol_pt"]
        self.set_curve_colors(job["colors"], line_width=lw, symbol_size=sy)
        self.run("doc -uw;")

        # 6) 配色核验
        readback = self.read_curve_colors()
        uniq = len(set(readback))
        color_ok = (uniq == n) if n > 1 else True
        # 7) 工程优先：先落 .opju，再导图片。导出失败也不会丢可编辑真源。
        paths = job["paths"]
        os.makedirs(paths["fig_dir"], exist_ok=True)
        # 导出必须按**读回的真实页面宽**缩放：expGraph 只认 width_inch，再按页面
        # 宽高比推高度。若用 requested 宽度而页面被 Origin 夹小过，导出图会整体
        # 被放大（实测 84.58mm 页面按 89mm 导出，高度从 60mm 变成 63.1mm）。
        page_now = geom.get("readback") or self.page_size()
        real_w_mm = _to_float(page_now.get("width_mm")) or p["width_mm"]
        real_h_mm = _to_float(page_now.get("height_mm")) or p["height_mm"]
        if abs(real_w_mm - p["width_mm"]) > 0.05 or abs(real_h_mm - p["height_mm"]) > 0.05:
            geom["export_width_mm"] = real_w_mm
            geom["export_size_mismatch"] = {
                "requested_mm": [p["width_mm"], p["height_mm"]],
                "actual_mm": [real_w_mm, real_h_mm],
                "note": "页面尺寸被 Origin 夹取；导出按真实尺寸，门禁会按真实值判定",
            }
        width_in = real_w_mm / MM_PER_INCH
        opju = None
        if save_project or "opju" in job["formats"]:
            self.save_project(paths["opju"])
            opju = paths["opju"]
        files = {}
        if job["image_formats"]:
            files = self.export_nature(paths["fig_dir"], name, width_in=width_in,
                                       dpi=job["dpi_line"],
                                       formats=job["image_formats"],
                                       png_dpi=job["dpi_raster"])

        # 8) 数据快照 + 可编辑 spec 文本
        snap = _write_data_snapshot(paths["data_dir"], name, headers, rows)
        spec_text = _write_spec_text(paths["spec_text"], sp)

        # 9) 可见性统计（用于门禁，防止“全是坐标轴”也 PASS）
        vis = _visibility(rows, job["xrange"], job["yrange"],
                          kind, sp)

        # 9b) 配色第二证据：Origin 10.x 的 GetNumProp("color") 读回不可靠（多条曲线
        # 常读成同一个值），但写入是生效的。读回数不足时，改拿「预期 palette 是否
        # 真的出现在导出图里」作证据 —— 比数颜色个数稳，灰阶配色也能核验。
        color_src = "com"
        palette_check = None
        if n > 1 and uniq < n and files.get("png"):
            try:
                import origin_qa
                palette_check = origin_qa._palette_hits(
                    files["png"], job["colors"][:n])
            except Exception:
                palette_check = None
            if palette_check and palette_check["verifiable"] > 0:
                hits = palette_check["hits"]
                need = palette_check["verifiable"]
                if hits >= min(n, need):
                    uniq = hits
                    color_ok = True
                    color_src = "image"

        # 10) 规格留档
        rec = cfg.default_spec_record(
            name, data_path=meta.get("source", ""), spec=sp,
            width=p["column"], n_curves=n,
            note="plotxy=%d colors_unique=%d/%d journal=%s %.1f×%.1fmm"
                 % (kind, uniq, n, p["journal"], p["width_mm"], p["height_mm"]),
            extra={"preset": p, "labels": {"x": sp["x"], "y": sp["y"]},
                   "files": files, "data_meta": meta,
                   "opju": opju, "opju_only": job["opju_only"],
                   "primary_output": "opju",
                   "data_snapshot": snap, "spec_text": spec_text,
                   "geometry": {"requested": geom.get("requested"),
                                "applied": geom.get("applied"),
                                "readback": geom.get("readback")},
                   "color_source": color_src,
                   "palette_check": palette_check,
                   "page": self.page_size(),
                   "legend": legend_box})
        with open(paths["spec"], "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, indent=2)

        info = {
            "headers": headers,
            "n_curves": n,
            "n_series_expected": nseries,
            "plot_code": kind,
            "color_ok": color_ok,
            "colors_unique": uniq,
            "color_source": color_src,
            "palette_check": palette_check,
            "palette": job["colors"][:n],
            "width_mm": p["width_mm"],
            "height_mm": p["height_mm"],
            "geom": geom,
            "page": self.page_size(),
            "font_sizes": sizes,
            "font_family": family,
            "font_index": font_rep.get("index"),
            "font_readback": font_rep,
            "legend_box": legend_box,
            "legend_on": legend_on,
            "x_label": sp["x"], "y_label": sp["y"],
            "title": title or sp["title"],
            "files": files,
            "opju": opju,
            "spec_file": paths["spec"],
            "spec_text": spec_text,
            "data_snapshot": snap,
            "dir": paths["fig_dir"],
            "data_meta": meta,
            "data_checks": job["data_checks"],
            "visibility": vis,
            "preset": p,
            "spec": sp,
            "formats": list(job["image_formats"]),
            "opju_only": job["opju_only"],
            "primary_output": opju,
            "dpi_raster": job["dpi_raster"],
            "dpi_line": job["dpi_line"],
        }

        # 11) 质量门禁
        import origin_qa
        qa = origin_qa.audit(info, p, expect_curves=nseries)
        info["qa"] = qa
        with open(paths["qa"], "w", encoding="utf-8") as f:
            json.dump(qa, f, ensure_ascii=False, indent=2)
        info["qa_file"] = paths["qa"]
        return info

    # -- 期刊导出 ---------------------------------------------------------
    def export_nature(self, out_dir, name, width_in=None, dpi=None,
                      formats=("png", "tif", "pdf", "eps"), png_dpi=300):
        os.makedirs(out_dir, exist_ok=True)
        if width_in is None:
            width_in = 89.0 / MM_PER_INCH
        line_dpi = int(dpi or 600)
        out = {}
        for fmt in formats:
            fmt = fmt.lower()
            if fmt in ("tif", "tiff"):
                use = line_dpi
            elif fmt in ("png", "jpg", "jpeg"):
                use = int(png_dpi)
            else:
                use = None
            out[fmt] = self.export(out_dir, name, fmt, dpi=use,
                                   width_inch=width_in)
        return out


def _fmt_snapshot(v):
    if v is None:
        return ""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if not math.isfinite(f):
        return ""
    return "%.10g" % f


def _write_data_snapshot(data_dir, name, headers, rows):
    """实际画进图的数据快照（NaN 写成空），utf-8-sig。"""
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, "%s.data.csv" % name)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        for r in rows:
            w.writerow([_fmt_snapshot(v) for v in r])
    return path


def _write_spec_text(path, sp):
    """写一份可直接编辑、可复跑的 spec 文本（不是 JSON 记录）。"""
    order = ["sheet", "x_col", "y_cols", "x", "y", "title", "plot",
             "journal", "column", "width", "height",
             "legend", "legend_pos", "logx", "logy", "xrange", "yrange",
             "colors", "line_width", "symbol_size",
             "font_axis", "font_tick", "font_legend", "font_family",
             "drop_suspect", "accept_unitless", "formats"]
    lines = ["# 可直接编辑并复跑：origin_kit.py plot --data <快照> --spec 本文件"]
    for k in order:
        v = sp.get(k)
        if k == "legend":
            lines.append("legend: %s" % ("true" if v else "false"))
            continue
        if v in ("", None, False):
            continue
        if isinstance(v, bool):
            v = "true" if v else "false"
        lines.append("%s: %s" % (k, v))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return path


def _visibility(rows, xr, yr, plot_code, sp):
    """统计每个系列落在坐标范围内的有限点数，用于「无可见曲线」门禁。"""
    ncol = max((len(r) for r in rows), default=0)
    per = []
    for j in range(1, ncol):
        total = visible = 0
        for r in rows:
            y = r[j] if j < len(r) else None
            if y is None:
                continue
            try:
                yf = float(y)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(yf):
                continue
            total += 1
            if yr and not (yr[0] <= yf <= yr[1]):
                continue
            if plot_code in (PLOT_BOX, PLOT_BAR_H):
                visible += 1
                continue
            x = r[0] if r else None
            if x is None:
                continue
            try:
                xf = float(x)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(xf):
                continue
            if xr and not (xr[0] <= xf <= xr[1]):
                continue
            visible += 1
        per.append({"series": j, "total": total, "visible": visible})
    return {"per_series": per,
            "total_visible": sum(p["visible"] for p in per),
            "total_points": sum(p["total"] for p in per),
            "x_range": xr, "y_range": yr}


# ---------------------------------------------------------------------------
# 像素核验（无 Origin 时的替代手段）
# ---------------------------------------------------------------------------

def probe_png(png, wong=None):
    """对导出的 PNG 做像素级核验。"""
    from PIL import Image
    import colorsys
    im = Image.open(png).convert("RGB")
    W, H = im.size
    px = im.load()
    tot = hit = 0
    pts = []
    for y in range(0, H, 2):
        for x in range(0, W, 2):
            r, g, b = px[x, y]
            _h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
            tot += 1
            if s * 100 > 40 and l * 100 > 80:
                hit += 1
                pts.append((x, y))
    frac = hit / float(tot) if tot else 0.0
    res = {"path": png, "size": (W, H), "colored_frac": round(frac, 4),
           "colored_px": len(pts), "blank": len(pts) < 20}

    if wong:
        from collections import Counter
        # getcolors 在 Pillow 13/14 都可用，避开已移除的 getdata
        cols = im.getcolors(maxcolors=1 << 24) or []
        c = Counter(dict((color, n) for n, color in cols))
        res["wong_hits"] = {"#%02x%02x%02x" % col: c.get(col, 0) for col in wong}
        res["wong_matched"] = sum(1 for v in res["wong_hits"].values() if v > 0)

    if pts:
        ys = [p[1] for p in pts]
        y0, y1 = min(ys), max(ys)
        height = max(1, y1 - y0)
        rowcount = {}
        for (_x, y) in pts:
            rowcount[y] = rowcount.get(y, 0) + 1
        colrows = {}
        for (x, y) in pts:
            colrows.setdefault(x // 2, set()).add(y)
        span = max((len(v) for v in colrows.values()), default=0)
        res["v_ratio"] = round(span / float(height), 3)
        res["wide_frac"] = round(
            max(rowcount.values()) / float(max(1, W)) if rowcount else 0.0, 3)
        res["likely"] = "UNDECIDED" if frac < 0.003 else "LINE_OR_SCATTER"
        res["confidence"] = "LOW"
        res["note"] = ("彩色像素少或形状特征接近时判型不可靠；"
                       "出图是否成功只认 DataPlots.Count，图型请用 ascii_view 直视。")
    return res


def ascii_view(png, w=76, h=24, wong=None):
    """把 PNG 降采样成 ASCII，用于「看」图型。"""
    from PIL import Image
    pal = wong or WONG
    im = Image.open(png).convert("RGB")
    sm = im.resize((w, h), Image.LANCZOS)
    px = sm.load()
    out = []
    for y in range(h):
        s = ""
        for x in range(w):
            r, g, b = px[x, y]
            mx, mn = max(r, g, b), min(r, g, b)
            if mx > 245 and mn > 245:
                s += " "
            elif mx < 110 and mn < 110:
                s += "#"
            elif (mx - mn) > 45:
                best, bi = 1e9, 0
                for i, (wr, wg, wb) in enumerate(pal):
                    d = (r - wr) ** 2 + (g - wg) ** 2 + (b - wb) ** 2
                    if d < best:
                        best, bi = d, i
                s += str((bi % 9) + 1)
            else:
                s += "."
        out.append(s)
    return out


# ---------------------------------------------------------------------------
# 自检
# ---------------------------------------------------------------------------

def _selftest(out_root=None):
    out_root = out_root or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "_nature_selftest")
    rows = [[i / 10.0, 2.0 * i / 10 + 0.3, (i / 10.0) ** 1.5 * 3,
             5.0 - i / 10.0, 0.5 * i / 10.0] for i in range(1, 21)]
    headers = ["Time", "A", "B", "C", "D"]
    spec = ("x: Time (min)\ny: Signal (a.u.)\nplot: line_symbol\n"
            "journal: nature\ncolumn: single\n")
    p = NaturePlotter(visible=False)
    try:
        info = p.figure((headers, rows), spec, out_root, "selftest", "Fig1")
        print("curves   :", info["n_curves"], "(plotxy=%d)" % info["plot_code"])
        print("color_ok :", info["color_ok"],
              "unique=%d/%d" % (info["colors_unique"], info["n_curves"]))
        print("size     : %.1f × %.1f mm" % (info["width_mm"], info["height_mm"]))
        print("qa       :", info["qa"]["summary"], "ok=", info["qa"]["ok"])
        import origin_qa
        origin_qa.print_report(info["qa"])
        return info
    finally:
        try:
            p.quit()
        except Exception:
            pass


if __name__ == "__main__":
    _selftest(sys.argv[1] if len(sys.argv) > 1 else None)
