# -*- coding: utf-8 -*-
"""数据歧义门禁。

原则：轴、列、行范围、图型不明确时**不猜**，返回结构化问题；
CLI 交互或 agent 选择后才继续。所有问题都带默认值，但默认值必须被显式接受。
"""

from __future__ import annotations

import json
import os
import re
import sys


class NeedsConfirmation(RuntimeError):
    """数据存在歧义，必须先让用户选择。"""

    def __init__(self, questions, defaults=None, stage="data"):
        self.questions = questions
        self.defaults = defaults or {}
        self.stage = stage
        msg = "数据信息不明确，需要用户确认 %d 项" % len(questions)
        super().__init__(msg)


def _generated_header(h, idx):
    s = str(h or "").strip()
    return (not s) or bool(re.match(r"^C\d+$", s, re.I))


def _has_unit(s):
    return bool(re.search(r"[\(\[]\s*[^\)\]]+\s*[\)\]]", str(s or "")))


def _looks_index(name, values):
    n = str(name or "").strip().lower()
    return n in ("no", "no.", "index", "idx", "#", "序号", "编号", "行号")


_SUMMARY_WORDS = ("mean", "average", "avg", "sd", "std", "sem", "median",
                  "total", "sum", "n=", "备注", "注", "平均", "均值",
                  "标准差", "合计", "总计", "统计")


def _summary_like(values):
    for v in values:
        s = str(v).strip().lower()
        if any(w in s for w in _SUMMARY_WORDS):
            return True
        if "±" in s:
            return True
    return False


def droppable_rows(meta, y_cols=None):
    """`drop_suspect` 真正该删掉的行号集合。

    一行只有在下面两种情况下才该被删：
      1. 它的 **Y 列** 里有非数值文本 —— 这行本来就画不出数值点；
      2. 它被识别为表尾统计（Mean/SD/合计/± …）。
    仅仅在首列放分类标签（Control / Drug-1 …）而 Y 列是正常数值的行**是数据行**，
    不能删。

    历史上 `_select_data` 删的是「凡含文本的行」，而确认问题只把表尾统计列进
    `suspect`，于是用户选「排除」会把分类标签行一起删掉，甚至清空整张表。
    现在两边共用本函数，问的和删的是同一个集合。
    """
    y_idx = None if y_cols is None else {c - 1 for c in y_cols}
    bad = set()
    for t in (meta.get("text_cells") or []):
        row = t.get("row")
        if not row:
            continue
        cols = {c - 1 for c in (t.get("cols") or [])}
        text_in_y = bool(cols & y_idx) if y_idx is not None else False
        if text_in_y or _summary_like(t.get("values") or []):
            bad.add(row)
    return bad


def _col_stats(headers, rows, meta):
    ncol = len(headers)
    numeric = [0] * ncol
    for r in rows:
        for j in range(ncol):
            v = r[j] if j < len(r) else None
            if v is None:
                continue
            try:
                float(v)
                numeric[j] += 1
            except (TypeError, ValueError):
                pass
    text = list(meta.get("text_counts") or [0] * ncol)
    return numeric, text


def _q(qid, prompt, options, default, why):
    return {"id": qid, "prompt": prompt, "options": options,
            "default": default, "why": why}


def list_sheets(path):
    ext = os.path.splitext(str(path))[1].lower()
    if ext not in (".xlsx", ".xlsm"):
        return []
    try:
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True)
        try:
            return list(wb.sheetnames)
        finally:
            wb.close()
    except Exception:
        return []


def sheet_question(sheets):
    return _q(
        "sheet", "Excel 有 %d 个工作表，用哪一个？" % len(sheets),
        [{"label": s, "value": s, "description": "第 %d 个" % (i + 1)}
         for i, s in enumerate(sheets)],
        sheets[0], "未指定 --sheet，不能猜活动表；不同表的数据可能不同。")


def detect(headers, rows, meta, spec):
    """返回 (questions, defaults)。空列表表示信息足够，可以继续。"""
    questions = []
    sp = spec or {}
    provided = set(sp.get("_provided") or [])
    ncol, nrow = len(headers), len(rows)
    numeric, text = _col_stats(headers, rows, meta)
    x_generated = _generated_header(headers[0] if headers else "", 0)
    x_index = _looks_index(headers[0] if headers else "",
                           [r[0] if r else None for r in rows])

    defaults = {
        "sheet": meta.get("sheet", ""),
        "x_col": 1,
        "y_cols": [j + 1 for j in range(1, ncol) if numeric[j] > 0],
        "x_title": (str(headers[0]).strip()
                    if headers and not _generated_header(headers[0], 0) else "X"),
        "y_title": ("Value" if ncol > 2 else
                    (str(headers[1]).strip()
                     if ncol > 1 and not _generated_header(headers[1], 1) else "Y")),
        "plot": "line_symbol",
        "data_range": "drop" if droppable_rows(
            meta, y_cols=[j + 1 for j in range(1, ncol) if numeric[j] > 0]
        ) else "include",
    }
    if nrow == 1:
        defaults["plot"] = "scatter"
    elif numeric[0] == 0:
        defaults["plot"] = "column"

    # 1) X 列
    if not str(sp.get("x_col") or "").strip():
        if x_generated or numeric[0] == 0 or x_index:
            opts = []
            if numeric[0] > 0:
                opts.append({"label": "用第一列 %s" % (headers[0] or "C1"),
                             "value": 1,
                             "description": "常规：首列作 X"})
            opts.append({"label": "用行号 1..N", "value": "__row__",
                         "description": "首列是序号/文本，不想当 X"})
            for j in range(1, min(ncol, 4)):
                if numeric[j] > 0:
                    opts.append({"label": "用第 %d 列 %s" % (j + 1, headers[j]),
                                 "value": j + 1,
                                 "description": "该列有 %d 个数值" % numeric[j]})
            if len(opts) < 3:
                opts.append({"label": "手动输入列号或列名", "value": "manual",
                             "description": "例如 2 或 Concentration"})
            questions.append(_q(
                "x_col", "X 轴用哪一列？",
                opts[:4], 1 if numeric[0] > 0 else "__row__",
                "首列是空表头/文本/序号，无法确定它是 X 还是编号。"))

    # 2) Y 列：只在表头缺失或列里有非数值时追问；全是数值且表头清楚则默认全用
    bad_y = [j + 1 for j in range(1, ncol)
             if _generated_header(headers[j], j) or numeric[j] == 0 or text[j] > 0]
    if not str(sp.get("y_cols") or "").strip() and bad_y:
        numeric_cols = [j + 1 for j in range(1, ncol) if numeric[j] > 0]
        opts = [{"label": "全部数值列（%d 列）" % len(numeric_cols),
                 "value": "numeric",
                 "description": "跳过文本/空表头列"}]
        for j in bad_y[:3]:
            opts.append({"label": "第 %d 列 %s" % (j + 1, headers[j] or "（空表头）"),
                         "value": j + 1,
                         "description": "数值 %d 个，文本 %d 个"
                                        % (numeric[j], text[j])})
        opts.append({"label": "手动选择", "value": "manual",
                     "description": "如 2,3 或 A,B"})
        questions.append(_q(
            "y_cols", "哪些列是要画的 Y 系列？",
            opts[:4], "numeric",
            "有列的表头为空，或整列不是数值；不能替你决定画哪几列。"))

    # 3) 轴标题与单位
    for axis, key, default in (("X", "x", defaults["x_title"]),
                               ("Y", "y", defaults["y_title"])):
        cur = str(sp.get(key) or "").strip()
        hdr = str(headers[0] if axis == "X" else (
            headers[1] if ncol > 1 else "")).strip()
        if not cur:
            opts = []
            if hdr and not _generated_header(hdr, 0):
                opts.append({"label": "用表头：%s" % hdr, "value": hdr,
                             "description": "直接采用列名"})
            opts.append({"label": "自定义", "value": "manual",
                         "description": "输入 物理量 (单位)"})
            opts.append({"label": "留空", "value": "",
                         "description": "不推荐，期刊通常要求轴标题与单位"})
            questions.append(_q(
                "%s_title" % key.lower(),
                "%s 轴标题写什么？" % axis,
                opts[:3], default,
                "轴标题为空，无法判断物理量与单位。"))
        elif not _has_unit(cur) and not sp.get("accept_unitless"):
            opts = [{"label": "保持：%s" % cur, "value": cur,
                     "description": "接受当前标题，单位仍未标"},
                    {"label": "自定义（补单位）", "value": "manual",
                     "description": "例如 Time (min)"}]
            if hdr and _has_unit(hdr):
                opts.insert(0, {"label": "用表头：%s" % hdr, "value": hdr,
                                "description": "表头已带单位"})
            questions.append(_q(
                "%s_title" % key.lower(),
                "%s 轴标题没有单位，补成什么？" % axis,
                opts[:3], cur,
                "「%s」看不出单位；期刊图需要 物理量 (单位)。" % cur))

    # 4) 图型
    if "plot" not in provided:
        q_opts = [
            {"label": "线 + 符号", "value": "line_symbol",
             "description": "连续变量、多系列"},
            {"label": "分组柱", "value": "column",
             "description": "分类比较"},
            {"label": "散点", "value": "scatter",
             "description": "相关关系，单系列"},
            {"label": "箱线图", "value": "box",
             "description": "分布比较，每个 Y 列一箱"},
        ]
        questions.append(_q(
            "plot", "这张图用什么图型？", q_opts, defaults["plot"],
            "spec 没有指定 plot；不同图型会改变图的含义。"))

    # 5) 数据范围：`drop_suspect` 删的是「Y 列含文本」或「表尾统计」的行，
    #    所以这里必须把同一集合原样报给用户，不能只报表尾统计。
    y_cols_for_drop = defaults.get("y_cols") or [
        j + 1 for j in range(1, len(headers)) if numeric[j] > 0]
    droppable = droppable_rows(meta, y_cols=y_cols_for_drop)
    defaults["data_range"] = "drop" if droppable else "include"
    if droppable and "drop_suspect" not in provided:
        rows_txt = "、".join(str(r) for r in sorted(droppable)[:6])
        more = " 等 %d 行" % len(droppable) if len(droppable) > 6 else ""
        questions.append(_q(
            "data_range",
            "第 %s 行%s的 Y 列含非数值文本或像表尾统计，是否排除？"
            % (rows_txt, more),
            [{"label": "排除这些行", "value": "drop",
              "description": "表尾 Mean/SD/备注不参与绘图"},
             {"label": "全部保留", "value": "include",
              "description": "保留原表行数，这些行在图中成为缺口"}],
            "drop",
            "只删 Y 列非数值或表尾统计的行；首列分类标签行会保留。"))

    return questions, defaults


def _spec_text(spec):
    lines = []
    for k, v in spec.items():
        if k.startswith("_"):
            continue
        if isinstance(v, bool):
            v = "true" if v else "false"
        if v in ("", None, []):
            continue
        if isinstance(v, (list, tuple)):
            v = ",".join(str(x) for x in v)
        lines.append("%s: %s" % (k, v))
    return "\n".join(lines)


def apply_answers(spec, answers):
    """把问题 id 映射回 spec。spec 可为文本或 dict，返回同类型。"""
    mapping = {
        "sheet": "sheet", "x_col": "x_col", "y_cols": "y_cols",
        "x_title": "x", "y_title": "y", "plot": "plot",
    }
    as_dict = isinstance(spec, dict)
    sp = dict(spec) if as_dict else None
    extra = []
    for qid, val in (answers or {}).items():
        if qid == "data_range":
            if as_dict:
                sp["drop_suspect"] = (val == "drop")
            else:
                extra.append("drop_suspect: %s"
                             % ("true" if val == "drop" else "false"))
            continue
        if qid in ("x_title", "y_title"):
            if as_dict:
                sp["accept_unitless"] = True
            else:
                extra.append("accept_unitless: true")
        if qid not in mapping:
            continue
        if qid == "y_cols" and isinstance(val, (list, tuple)):
            val = ",".join(str(x) for x in val)
        if qid == "y_cols" and val == "numeric":
            continue  # 默认全数值列，无需写 spec
        if as_dict:
            sp[mapping[qid]] = val
        else:
            extra.append("%s: %s" % (mapping[qid], val))
    if as_dict:
        return sp
    base = str(spec or "").rstrip()
    return base + ("\n" if base else "") + "\n".join(extra)


def apply_defaults(spec, defaults):
    return apply_answers(spec, defaults)


def prompt(questions, stream=None):
    """终端交互。返回 answers dict。非交互环境不要调用。"""
    stream = stream or sys.stderr
    print("\n需要确认 %d 项（直接回车用默认值）：" % len(questions), file=stream)
    answers = {}
    for i, q in enumerate(questions, 1):
        print("\n[%d] %s" % (i, q["prompt"]), file=stream)
        print("    原因：%s" % q["why"], file=stream)
        for k, opt in enumerate(q["options"], 1):
            print("    %d) %s  — %s"
                  % (k, opt["label"], opt.get("description", "")), file=stream)
        default = q.get("default")
        raw = input("    选择编号/直接输入值 [默认 %r]: " % default).strip()
        if not raw:
            answers[q["id"]] = default
        elif raw.isdigit() and 1 <= int(raw) <= len(q["options"]):
            answers[q["id"]] = q["options"][int(raw) - 1]["value"]
        else:
            answers[q["id"]] = raw
    return answers


def to_json(questions, defaults=None):
    return json.dumps({"needs_confirmation": True,
                       "questions": questions,
                       "defaults": defaults or {}},
                      ensure_ascii=False, indent=2)
