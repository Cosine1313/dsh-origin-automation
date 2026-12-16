# -*- coding: utf-8 -*-
"""
origin_qa.py —— 出图后的质量门禁。

原则：只信**读回值**和**文件事实**，不信「命令返回 True」或「配置里写了」。
任何一项无法验证，就报 WARN/FAIL，不补写 PASS。

对外接口：
  audit(info, preset)   -> dict  完整报告（含 checks 列表与 ok）
  verify_files(...)     -> dict  只查 png/tif 的独立核验
  print_report(report)  -> None  终端表格
"""

from __future__ import annotations

import json
import os
import re

MM_PER_INCH = 25.4

_UNIT_WORDS = (
    "nm", "um", "µm", "mm", "cm", "m", "nM", "uM", "µM", "mM", "M",
    "s", "min", "h", "hr", "d", "day", "K", "°C", "C",
    "V", "mV", "A", "mA", "µA", "W", "mW", "Hz", "kHz", "MHz",
    "a.u.", "AU", "rpm", "g", "mg", "µg", "ng", "pg", "L", "mL", "µL", "nL",
    "Pa", "kPa", "MPa", "bar", "psi", "mol", "mmol", "µmol", "nmol",
    "%", "‰", "ppm", "ppb", "Da", "kDa", "bp", "kb", "nt",
)


def _check(name, status, detail, fix=""):
    return {"name": name, "status": status, "detail": detail, "fix": fix}


def axis_label_lint(label):
    s = str(label or "").strip()
    if not s:
        return False, "轴标题为空"
    if "(" in s or "（" in s or "[" in s:
        return True, ""
    for w in _UNIT_WORDS:
        m = re.match(r"^(.*\S)\s+%s$" % re.escape(w), s)
        if m:
            return False, "「%s」缺单位括号，建议写成 %s (%s)" % (s, m.group(1), w)
        if re.search(r"(^|[\s/·])%s($|[\s/·])" % re.escape(w), s):
            return False, "「%s」含单位词但没加括号，建议写成「物理量 (单位)」" % s
    return True, ""


def _png_info(png):
    from PIL import Image
    im = Image.open(png)
    try:
        mode = im.mode
        W, H = im.size
        rgb = im.convert("RGB")
    finally:
        im.close()
    try:
        rgb.thumbnail((800, 800))
        px = rgb.load()
        w, h = rgb.size
        total = w * h
        ink = colored = 0
        for y in range(h):
            for x in range(w):
                r, g, b = px[x, y]
                if not (r > 245 and g > 245 and b > 245):
                    ink += 1
                mx, mn = max(r, g, b), min(r, g, b)
                if mx - mn > 45 and mx > 100:
                    colored += 1
    finally:
        rgb.close()
    return {"size": (W, H), "mode": mode,
            "ink_frac": ink / float(total),
            "colored_frac": colored / float(total)}


def _palette_hits(png, colors, tol=30.0, min_frac=0.0004):
    """核验「预期配色是否真的出现在导出图里」。

    比"数图里有几种颜色"更可靠：抗锯齿会把一条线混白成十几个 RGB，单纯计数会
    高估（单色图能数出 4 色）或低估（灰阶配色没有色相）。这里直接拿 palette 里
    的每个颜色去图里找：线芯像素与预期色的距离小于 tol 才算命中。

    返回 dict：hits（命中的预期色数）/ per_color（每个色的占比）/ 以及
    unverifiable（太暗、与文字和坐标轴同色而无法用像素区分的颜色名）。
    """
    from PIL import Image
    try:
        import numpy as np
    except Exception:
        return None
    try:
        with Image.open(png) as im:
            rgb = im.convert("RGB")
            rgb.thumbnail((900, 900))
            arr = np.asarray(rgb, dtype=np.float32)
    except Exception:
        return None
    if arr.size == 0:
        return None
    total = float(arr.shape[0] * arr.shape[1])
    flat = arr.reshape(-1, 3)
    per_color = []
    hits = 0
    unverifiable = []
    for idx, color in enumerate(colors):
        c = np.asarray(color[:3], dtype=np.float32)
        lum = float(0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2])
        if lum < 30.0:
            # 纯黑/极暗：与坐标轴、刻度文字同色，像素上无法区分，不参与计数
            unverifiable.append(idx)
            per_color.append({"index": idx, "rgb": [int(v) for v in c],
                              "frac": None, "hit": None, "reason": "dark"})
            continue
        dist = np.sqrt(((flat - c) ** 2).sum(axis=1))
        count = int((dist <= tol).sum())
        frac = count / total
        hit = frac >= min_frac
        if hit:
            hits += 1
        per_color.append({"index": idx, "rgb": [int(v) for v in c],
                          "frac": round(frac, 5), "hit": hit})
    return {"hits": hits, "per_color": per_color,
            "unverifiable": unverifiable,
            "verifiable": len(colors) - len(unverifiable)}


def _tif_info(tif):
    from PIL import Image
    im = Image.open(tif)
    try:
        dpi = im.info.get("dpi")
        return {"size": im.size, "mode": im.mode,
                "dpi": (float(dpi[0]), float(dpi[1])) if dpi else None}
    finally:
        im.close()


def verify_files(png=None, tif=None, width_mm=None, height_mm=None,
                 dpi=300, tif_dpi=600):
    """独立核验 PNG/TIFF。至少需要一个文件，否则 FAIL。"""
    checks = []
    if not png and not tif:
        return {"ok": False, "summary": {"pass": 0, "warn": 0, "fail": 1},
                "checks": [_check("input", "FAIL", "没有提供 --png 或 --tif",
                                  "至少指定一个待核验文件")],
                "stats": None}

    stats = None
    if png:
        if not os.path.exists(png):
            checks.append(_check("png_exists", "FAIL", "找不到 %s" % png))
        else:
            try:
                stats = _png_info(png)
            except Exception as e:
                checks.append(_check("png_read", "FAIL", "读图失败：%r" % e))
                stats = None
            if stats:
                checks.append(_check("png_exists", "PASS",
                                     "%s（%d×%d, %.1f KB）"
                                     % (os.path.basename(png), stats["size"][0],
                                        stats["size"][1], os.path.getsize(png) / 1024.0)))
                if stats["mode"] != "RGB":
                    checks.append(_check("png_rgb", "FAIL",
                                         "源 PNG 模式为 %s，期刊要求 RGB" % stats["mode"],
                                         "用 export(fmt='png') 重新导出"))
                else:
                    checks.append(_check("png_rgb", "PASS", "RGB"))
                if stats["ink_frac"] < 0.002:
                    checks.append(_check("png_not_blank", "FAIL",
                                         "墨迹占比 %.4f，图基本是空白" % stats["ink_frac"],
                                         "检查数据、坐标范围、空列"))
                else:
                    checks.append(_check("png_not_blank", "PASS",
                                         "墨迹占比 %.3f" % stats["ink_frac"]))
                if width_mm:
                    expect = int(round(width_mm / MM_PER_INCH * dpi))
                    got = stats["size"][0]
                    tol = max(3, int(expect * 0.02))
                    if abs(got - expect) > tol:
                        checks.append(_check(
                            "png_width_px", "FAIL",
                            "实际宽 %d px，按 %.1f mm×%d dpi 应为 %d px"
                            % (got, width_mm, dpi, expect),
                            "检查 page.width（mil）与 tr1.width（英寸）"))
                    else:
                        checks.append(_check("png_width_px", "PASS",
                                             "%d px ≈ %.1f mm @%ddpi"
                                             % (got, width_mm, dpi)))
                if height_mm:
                    expect = int(round(height_mm / MM_PER_INCH * dpi))
                    got = stats["size"][1]
                    tol = max(3, int(expect * 0.02))
                    if abs(got - expect) > tol:
                        checks.append(_check("png_height_px", "FAIL",
                                             "实际高 %d px，应为 %d px" % (got, expect)))
                    else:
                        checks.append(_check("png_height_px", "PASS",
                                             "%d px ≈ %.1f mm" % (got, height_mm)))

    if tif:
        if not os.path.exists(tif):
            checks.append(_check("tif_exists", "FAIL", "找不到 %s" % tif))
        else:
            try:
                info = _tif_info(tif)
            except Exception as e:
                checks.append(_check("tif_read", "FAIL", "读 TIFF 失败：%r" % e))
                info = None
            if info:
                checks.append(_check("tif_exists", "PASS",
                                     "%d×%d px, %.1f KB"
                                     % (info["size"][0], info["size"][1],
                                        os.path.getsize(tif) / 1024.0)))
                if info["mode"] != "RGB":
                    checks.append(_check("tif_rgb", "FAIL",
                                         "TIFF 模式 %s，应为 RGB" % info["mode"]))
                else:
                    checks.append(_check("tif_rgb", "PASS", "RGB"))
                if not info["dpi"]:
                    checks.append(_check("tif_dpi", "FAIL", "TIFF 没有 dpi 标签",
                                         "用 export(fmt='tif', dpi=...) 重导"))
                else:
                    dx, dy = info["dpi"]
                    want = tif_dpi or dpi
                    if (abs(dx - want) / float(want) > 0.02
                            or abs(dy - want) / float(want) > 0.02):
                        checks.append(_check("tif_dpi", "FAIL",
                                             "X/Y dpi=(%.0f,%.0f)，期望 %s"
                                             % (dx, dy, want)))
                    else:
                        checks.append(_check("tif_dpi", "PASS",
                                             "X/Y dpi=(%.0f,%.0f)" % (dx, dy)))
                    if width_mm and height_mm:
                        pw = info["size"][0] / dx * MM_PER_INCH
                        ph = info["size"][1] / dy * MM_PER_INCH
                        if (abs(pw - width_mm) > max(0.6, width_mm * 0.02)
                                or abs(ph - height_mm) > max(0.6, height_mm * 0.02)):
                            checks.append(_check(
                                "tif_physical", "FAIL",
                                "TIFF 物理尺寸 %.1f×%.1f mm，期望 %.1f×%.1f mm"
                                % (pw, ph, width_mm, height_mm)))
                        else:
                            checks.append(_check("tif_physical", "PASS",
                                                 "物理尺寸 %.1f×%.1f mm" % (pw, ph)))
    fails = [c for c in checks if c["status"] == "FAIL"]
    warns = [c for c in checks if c["status"] == "WARN"]
    return {"ok": not fails,
            "summary": {"pass": len(checks) - len(fails) - len(warns),
                        "warn": len(warns), "fail": len(fails)},
            "checks": checks, "stats": stats}


def _add_font_checks(checks, info):
    fs = info.get("font_sizes") or {}
    for key, label in (("axis_title", "轴标题"), ("tick", "刻度"),
                       ("legend", "图例")):
        item = fs.get(key)
        if not item:
            checks.append(_check("font_%s" % key, "WARN", "没有读回记录"))
            continue
        if key == "legend" and item.get("requested") == "removed":
            ok = item.get("ok")
            checks.append(_check("legend_removed", "PASS" if ok else "FAIL",
                                 "图例删除%s" % ("成功" if ok else "失败：仍有图例对象"),
                                 "检查 GraphObject Legend 是否 Destroy"))
            continue
        if not item.get("ok"):
            checks.append(_check("font_%s" % key, "FAIL",
                                 "%s字号写入/读回失败（请求 %s，读回 %s）"
                                 % (label, item.get("requested"), item.get("read")),
                                 "确认属性名与对象存在"))
            continue
        req, got = item.get("requested"), item.get("read")
        if isinstance(req, (int, float)) and isinstance(got, (int, float)):
            if abs(float(req) - float(got)) > 0.51:
                checks.append(_check("font_%s" % key, "FAIL",
                                     "%s字号 %.1f pt，读回 %.1f pt" % (label, req, got)))
            else:
                checks.append(_check("font_%s" % key, "PASS",
                                     "%s %.1f pt（读回 %.1f）" % (label, req, got)))
        else:
            checks.append(_check("font_%s" % key, "WARN",
                                 "无法比较字号（请求 %r，读回 %r）" % (req, got)))

    fr = info.get("font_readback") or {}
    if not fr:
        checks.append(_check("font_family", "FAIL", "没有字体读回记录"))
    elif not fr.get("ok"):
        checks.append(_check("font_family", "FAIL",
                             "字体读回不一致：%s" % (fr.get("mismatch") or "未知"),
                             "LabTalk 需用 font(Arial) 取索引"))
    elif not fr.get("index") or fr["index"] <= 1:
        checks.append(_check("font_family", "FAIL",
                             "字体索引 %s 等于默认" % fr.get("index")))
    else:
        checks.append(_check("font_family", "PASS",
                             "%s（索引 %s）"
                             % (info.get("font_family", "Arial"), fr["index"])))


def audit(info, preset=None, expect_curves=None):
    """对 figure() 的返回做全量交付前检查。"""
    checks = []
    preset = preset or {}
    files = info.get("files") or {}
    n = info.get("n_curves")
    expect = expect_curves if expect_curves is not None else info.get("n_series_expected")

    # 主产物优先：.opju 是唯一可继续精修的真源，先检查
    opju_path = info.get("opju") or info.get("primary_output")
    if opju_path and os.path.exists(opju_path) and os.path.getsize(opju_path) >= 1024:
        checks.append(_check("opju_primary", "PASS",
                             "主产物 .opju 已保存（%.1f KB）"
                             % (os.path.getsize(opju_path) / 1024.0)))
    elif info.get("opju_only"):
        checks.append(_check("opju_primary", "FAIL",
                             "要求只出工程，但没有生成 .opju",
                             "检查 save_project / 目录写权限"))
    else:
        checks.append(_check("opju_primary", "WARN",
                             "没有记录 .opju 路径"))

    if expect is not None:
        if n == expect:
            checks.append(_check("curves", "PASS", "%d 条曲线，与预期一致" % n))
        else:
            checks.append(_check("curves", "FAIL",
                                 "实际 %s 条，预期 %s 条" % (n, expect),
                                 "看 DataPlots.Count 与 iy 列号"))

    uniq = info.get("colors_unique")
    if n and n > 1:
        # 首选 COM 读回值；Origin 10.x 的 GetNumProp("color") 不可靠（多条曲线常读成
        # 同一个值），但写入是生效的。读回值不足时改用像素证据：拿预期 palette 去图里
        # 找，命中的颜色个数才是「真的区分开了」的证据。
        src = info.get("color_source")
        pal = info.get("palette_check")
        if pal is None and files.get("png"):
            pal = _palette_hits(files["png"], info.get("palette") or [])
            if pal is not None:
                info["palette_check"] = pal
        pal_hits = None
        if pal and pal.get("verifiable", 0) > 0:
            pal_hits = pal["hits"]
        if uniq is not None and uniq >= n and src != "image":
            checks.append(_check("colors", "PASS", "%d/%d 条曲线颜色互不相同" % (uniq, n)))
        elif pal_hits is not None and pal_hits >= n:
            checks.append(_check(
                "colors", "PASS",
                "导出图里 %d 条曲线各自的配色都在（像素核验）；COM 读回只有 %s 个，"
                "Origin 10.x 的 color 读回不可靠，以像素为准" % (pal_hits, uniq)))
        elif uniq is None and pal_hits is None:
            checks.append(_check("colors", "FAIL", "未读回颜色数，也无法从导出图像素核验"))
        else:
            best = pal_hits if pal_hits is not None else uniq
            checks.append(_check("colors", "FAIL",
                                 "只有 %s 种配色真的出现在图里（共 %d 条曲线）" % (best, n),
                                 "该 plot 编号可能共用颜色；折线改用 202"))

    # 页面尺寸只认读回值
    page = info.get("page") or {}
    pw, ph = page.get("width_mm"), page.get("height_mm")
    if not pw or not ph:
        checks.append(_check("page_size", "FAIL", "页面尺寸读回失败（page.width/height）"))
    else:
        for key, label, want in (("width", "宽", info.get("width_mm")),
                                 ("height", "高", info.get("height_mm"))):
            got = pw if key == "width" else ph
            if not want:
                continue
            if abs(float(got) - float(want)) > 0.6:
                checks.append(_check("page_%s" % key, "FAIL",
                                     "页面%s %.2f mm，期望 %.2f mm" % (label, got, want),
                                     "page.width 单位是 mil；下限/上限检查"))
            else:
                checks.append(_check("page_%s" % key, "PASS",
                                     "页面%s %.2f mm" % (label, got)))

    _add_font_checks(checks, info)

    if info.get("legend_on"):
        box = info.get("legend_box") or {}
        if not box:
            checks.append(_check("legend_inside", "FAIL", "没有图例位置记录"))
        elif not box.get("inside"):
            checks.append(_check("legend_inside", "FAIL",
                                 "图例越界：left=%s top=%s right=%s bottom=%s，页面 %s×%s"
                                 % (box.get("left_mil"), box.get("top_mil"),
                                    box.get("right_mil"), box.get("bottom_mil"),
                                    box.get("page_width_mil"), box.get("page_height_mil")),
                                 "换 legend_pos 或缩短系列名"))
        else:
            checks.append(_check("legend_inside", "PASS",
                                 "图例在页面内（%s）" % box.get("position", "")))
    else:
        checks.append(_check("legend_inside", "PASS", "legend=false，无需定位"))

    for key, lab in (("x", info.get("x_label")), ("y", info.get("y_label"))):
        ok, hint = axis_label_lint(lab)
        if not str(lab or "").strip():
            checks.append(_check("axis_%s" % key, "WARN",
                                 "%s 轴标题为空" % key.upper(),
                                 "spec 里给 x / y 赋值，单位放括号内"))
        elif not ok:
            checks.append(_check("axis_%s_unit" % key, "WARN", hint,
                                 "改成「物理量 (单位)」"))
        else:
            checks.append(_check("axis_%s" % key, "PASS", str(lab)))

    if info.get("title") and preset.get("allow_title") is False:
        checks.append(_check("title_policy", "WARN",
                             "图内标题「%s」；%s 通常把标题放图注"
                             % (info["title"], preset.get("preset_label", "该期刊")),
                             "不写 title，或在图注里给标题"))

    vis = info.get("visibility") or {}
    if vis:
        if vis.get("total_visible", 0) <= 0:
            checks.append(_check("data_visible", "FAIL",
                                 "所有系列在坐标范围内都没有可见点（范围 %s / %s）"
                                 % (vis.get("x_range"), vis.get("y_range")),
                                 "检查 xrange/yrange 是否把数据全排除"))
        else:
            zero = [p["series"] for p in vis.get("per_series", []) if p["visible"] == 0]
            if zero:
                checks.append(_check("data_visible", "WARN",
                                     "系列 %s 在范围内没有可见点" % zero))
            checks.append(_check("data_visible", "PASS",
                                 "可见点 %d/%d" % (vis.get("total_visible"),
                                                   vis.get("total_points"))))

    if info.get("plot_code") == 206:
        checks.append(_check(
            "box_style", "WARN",
            "箱线图的箱体/须线/中位线组件未逐项读回配色，需人工目视确认",
            "打开 .opju 在 Plot Details 里核对 Box/Whisker/Median 颜色"))

    for w in (info.get("data_checks") or {}).get("warnings", []):
        checks.append(_check("data_quality", "WARN", w))

    file_rep = {"checks": [], "stats": None}
    if info.get("opju_only"):
        checks.append(_check("opju_only", "PASS",
                             "仅工程模式：只输出可编辑 .opju，未导图片"))
    elif files.get("png") or files.get("tif") or files.get("tiff"):
        file_rep = verify_files(
            png=files.get("png"), tif=files.get("tif") or files.get("tiff"),
            width_mm=info.get("width_mm"), height_mm=info.get("height_mm"),
            dpi=int(preset.get("dpi_raster") or 300),
            tif_dpi=int(preset.get("dpi_line") or 600))
        checks.extend(file_rep["checks"])
    else:
        checks.append(_check("outputs", "FAIL",
                             "既没有 .opju，也没有任何图片输出",
                             "检查 save_project / formats"))

    for fmt in ("pdf", "eps"):
        p = files.get(fmt)
        if p:
            if os.path.exists(p) and os.path.getsize(p) > 1024:
                checks.append(_check("%s_exists" % fmt, "PASS",
                                     "%.1f KB" % (os.path.getsize(p) / 1024.0)))
            else:
                checks.append(_check("%s_exists" % fmt, "FAIL", "缺失或过小：%s" % p))

    for key, label, minimum in (("data_snapshot", "数据快照", 16),
                                ("spec_file", "规格留档", 32),
                                ("spec_text", "可编辑 spec", 16)):
        p = info.get(key)
        if not p:
            checks.append(_check(key, "WARN", "没有记录 %s 路径" % label))
        elif os.path.exists(p) and os.path.getsize(p) >= minimum:
            checks.append(_check(key, "PASS", "%s已保存" % label))
        else:
            checks.append(_check(key, "FAIL", "%s缺失或过小：%s" % (label, p)))

    try:
        with open(info.get("spec_file", ""), "r", encoding="utf-8") as f:
            json.load(f)
        checks.append(_check("spec_json", "PASS", "spec.json 可解析"))
    except Exception as e:
        checks.append(_check("spec_json", "FAIL", "spec.json 不可解析：%r" % e))

    fails = [c for c in checks if c["status"] == "FAIL"]
    warns = [c for c in checks if c["status"] == "WARN"]
    return {
        "ok": not fails,
        "summary": {"pass": len(checks) - len(fails) - len(warns),
                    "warn": len(warns), "fail": len(fails)},
        "checks": checks,
        "stats": file_rep.get("stats"),
    }


def print_report(rep, title="出图质量核验"):
    icon = {"PASS": "[PASS]", "WARN": "[WARN]", "FAIL": "[FAIL]"}
    print("=" * 74)
    print(title)
    print("=" * 74)
    for c in rep["checks"]:
        print("%-6s %-20s %s" % (icon[c["status"]], c["name"], c["detail"]))
        if c["status"] != "PASS" and c.get("fix"):
            print("       → %s" % c["fix"])
    s = rep.get("summary") or {}
    print("-" * 74)
    print("PASS %d · WARN %d · FAIL %d · %s"
          % (s.get("pass", 0), s.get("warn", 0), s.get("fail", 0),
             "技术检查通过，图形内容仍需人工复核" if rep["ok"] else "不要交付，先修 FAIL 项"))
    print("=" * 74)
