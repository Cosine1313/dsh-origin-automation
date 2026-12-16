# -*- coding: utf-8 -*-
"""
origin_kit.py —— 命令行入口。不用写 Python 也能出图。

子命令：
  doctor   环境体检（静态检查，不启动 Origin）
  env      找一个装了 pywin32/numpy 的解释器
  init     生成 spec 模板 / 批量清单 / 示例数据
  plot     单图：数据 + spec -> 期刊图件 + 质量报告
  batch    批量：按 manifest.json 串行出图
  verify   只核验已有 PNG/TIFF（不需要 Origin）

退出码：
  0 成功
  1 参数或数据错误
  2 出图/质量门禁失败
  3 环境不满足（含已有 Origin 会话保护）
  4 批量任务有失败项

约定：加 --json 时 stdout 只输出一个 JSON 对象，人读信息全部走 stderr。
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import origin_config as cfg
import origin_confirm as confirm
import origin_presets as presets
import origin_qa

EXIT_OK, EXIT_ARG, EXIT_PLOT, EXIT_ENV, EXIT_BATCH, EXIT_CONFIRM = 0, 1, 2, 3, 4, 5

SPEC_TEMPLATE = """# Origin 出图规格。键: 值；# 开头为注释。
# 只写需要的键，其余走期刊预设默认值。

# sheet: Data1            # Excel 多表时必须指定
# x_col: 1               # X 列号或表头名；__row__ 表示用行号
# y_cols: 2,3            # Y 列；不写=全部数值列
x: Concentration (nM)
y: Fluorescence (a.u.)
plot: line_symbol          # line / line_symbol / scatter / column / box / bar
journal: nature            # nature / acs / rsc
column: single             # single / 1.5 / double
legend: true
# legend_pos: outside-top  # outside-top / top-right / top-left / bottom-right / bottom-left
# height: 60               # 毫米；不写用预设默认
# colors: wong             # wong / gray
# logx: false
# logy: false
# xrange: 0,100
# yrange: 0,1.5
# line_width: 1.0          # 磅
# symbol_size: 5
# font_axis: 7
# font_tick: 7
# font_legend: 7
# font_family: Arial
# formats: png,tif,pdf,eps
"""


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------

def _looks_like_path(s):
    return (("\\" in s) or ("/" in s) or
            s.lower().endswith((".spec", ".txt", ".json", ".ini")))


def _read_spec_arg(spec_arg, sets):
    """--spec 文件 / 内联文本 / --set 覆盖，合并成 spec 文本。"""
    text = ""
    if spec_arg:
        if os.path.isfile(spec_arg):
            with open(spec_arg, "r", encoding="utf-8-sig") as f:
                text = f.read()
        elif _looks_like_path(spec_arg):
            raise ValueError("spec 文件不存在：%s" % os.path.abspath(spec_arg))
        elif ":" in spec_arg or "=" in spec_arg:
            text = spec_arg
        else:
            raise ValueError(
                "--spec 既不是存在的文件，也不像 key: value 文本：%r" % spec_arg)
    if sets:
        extra = []
        for item in sets:
            if "=" not in item:
                raise ValueError("--set 需要 key=value 形式：%r" % item)
            k, v = item.split("=", 1)
            extra.append("%s: %s" % (k.strip(), v.strip()))
        text = (text + "\n" if text else "") + "\n".join(extra)
    return text


def _print_plan(job):
    print("出图计划（dry-run，未启动 Origin）")
    print("-" * 62)
    rows = [("data", job["meta"].get("source", "")),
            ("sheet", job["meta"].get("sheet", "")),
            ("n_rows", len(job["rows"])),
            ("n_cols", len(job["headers"])),
            ("n_series", job["n_series"]),
            ("plot", "%s (%d)" % (job["plot_key"], job["plot_code"])),
            ("journal", job["preset"]["preset_label"]),
            ("column", job["column"]),
            ("width_mm", round(job["width_mm"], 1)),
            ("height_mm", round(job["height_mm"], 1)),
            ("dpi_png", job["dpi_raster"]),
            ("dpi_tif", job["dpi_line"]),
            ("formats", ",".join(job["formats"])),
            ("x", job["spec"].get("x", "")),
            ("y", job["spec"].get("y", "")),
            ("out", job["paths"]["fig_dir"])]
    for k, v in rows:
        if v not in (None, ""):
            print("%-10s %s" % (k, v))
    warns = job["data_checks"].get("warnings", [])
    if warns:
        print("warnings  ")
        for w in warns:
            print("           - %s" % w)
    unknown = job["spec"].get("_unknown") or []
    if unknown:
        print("unknown   ")
        for u in unknown:
            print("           - %s" % u)
    print("-" * 62)


# ---------------------------------------------------------------------------
# 子命令
# ---------------------------------------------------------------------------

def cmd_doctor(args):
    rep = cfg.preflight(verbose=not args.json)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2, default=str))
    return EXIT_OK if rep["ok"] else EXIT_ENV


def cmd_env(args):
    rows = cfg.find_python_with_deps()
    rec = next((r["exe"] for r in rows if r["ok"]), None)
    if args.json:
        print(json.dumps({"recommended": rec, "candidates": rows},
                         ensure_ascii=False, indent=2))
        return EXIT_OK if rec else EXIT_ENV
    print("Python 解释器探测（需要 pywin32 + numpy）")
    print("-" * 70)
    for r in rows:
        mark = "[*]" if r["ok"] else "[ ]"
        miss = "、".join(r["missing"]) or "-"
        print("%s %-62s %-9s 缺:%s" % (mark, r["exe"], r["version"], miss))
    print("-" * 70)
    if rec:
        print('推荐：& "%s" "%s" doctor'
              % (rec, os.path.abspath(__file__)))
        return EXIT_OK
    print("没有找到同时装了 pywin32 与 numpy 的解释器。")
    print('  "<python.exe>" -m pip install pywin32 numpy "Pillow<14" openpyxl')
    return EXIT_ENV


def cmd_init(args):
    d = os.path.abspath(args.dir)
    os.makedirs(d, exist_ok=True)
    name = args.name or "Fig1"
    spec_path = os.path.join(d, "%s.spec" % name)
    demo = os.path.join(d, "demo.csv")
    batch = os.path.join(d, "batch.json")
    if not os.path.exists(spec_path) or args.force:
        with open(spec_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(SPEC_TEMPLATE)
    if not os.path.exists(demo) or args.force:
        with open(demo, "w", encoding="utf-8", newline="\n") as f:
            f.write("Concentration (nM),Sample A,Sample B,Sample C\n")
            for i in range(1, 9):
                f.write("%d,%.2f,%.2f,%.2f\n"
                        % (i * 10, 0.12 * i + 0.05, 0.18 * i + 0.02, 0.09 * i + 0.1))
    if not os.path.exists(batch) or args.force:
        with open(batch, "w", encoding="utf-8", newline="\n") as f:
            json.dump({
                "out": "out", "project": "paper1",
                "defaults": {"journal": "nature", "column": "single"},
                "figures": [{"data": "demo.csv", "name": "Fig1",
                             "spec": {"x": "Concentration (nM)",
                                      "y": "Response (a.u.)",
                                      "plot": "line_symbol"}}],
            }, f, ensure_ascii=False, indent=2)
    files = [spec_path, demo, batch]
    kit = os.path.abspath(__file__)
    cmd = ('& "%s" "%s" plot --data "%s" --spec "%s" --out "%s" '
           '--project paper1 --name %s --dry-run'
           % (sys.executable, kit, demo, spec_path,
              os.path.join(d, "out"), name))
    if args.json:
        print(json.dumps({"files": files, "next": cmd},
                         ensure_ascii=False, indent=2))
        return EXIT_OK
    print("已生成：")
    for p in files:
        print("  " + p)
    print("\n下一步（PowerShell 可直接粘贴）：")
    print("  " + cmd)
    return EXIT_OK


def _load_answers(path):
    if not path:
        return None
    with open(path, "r", encoding="utf-8-sig") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("--answers 需要 JSON 对象")
    return data


def _print_questions(questions, defaults, as_json, log):
    if as_json:
        print(confirm.to_json(questions, defaults))
    else:
        log("\n[需要确认] 数据信息不明确，未启动 Origin、未出图。")
        for i, q in enumerate(questions, 1):
            log("  %d) %s" % (i, q["prompt"]))
            for opt in q["options"]:
                log("       - %s" % opt["label"])
        log("  可加 --interactive 逐项选择，或用 --answers answers.json 提供选择。")


def _prepare_with_prompt(on, args, spec, formats, log):
    """prepare_job + 歧义问题处理。返回 (job, spec, code)。"""
    answers = _load_answers(args.answers)
    for _ in range(6):
        try:
            job = on.prepare_job(
                args.data, spec, args.out, args.project, args.name,
                sheet=args.sheet, allow_formula=args.allow_formula,
                journal=args.journal, column=args.column,
                width_mm=args.width, height_mm=args.height,
                dpi=args.dpi, formats=formats)
            return job, spec, EXIT_OK
        except confirm.NeedsConfirmation as e:
            if answers is None and args.accept_defaults:
                answers = dict(e.defaults)
            if answers is None and args.interactive:
                if not sys.stdin.isatty():
                    log("[需要确认] --interactive 需要真实终端；请改用 --answers")
                    return None, spec, EXIT_CONFIRM
                answers = confirm.prompt(e.questions)
            if answers is None:
                _print_questions(e.questions, e.defaults, args.json, log)
                return None, spec, EXIT_CONFIRM
            spec = confirm.apply_answers(spec, answers)
            answers = None
    log("[参数] 歧义问题超过 5 轮仍未解决")
    return None, spec, EXIT_ARG


def cmd_plot(args):
    import origin_nature as on
    from origin_plot import OriginSessionBusy

    log = (lambda *a, **k: print(*a, file=sys.stderr, **k)) if args.json else print
    formats = ("opju",) if args.opju_only else args.formats
    try:
        spec = _read_spec_arg(args.spec, args.set)
    except ValueError as e:
        log("[参数] %s" % e)
        return EXIT_ARG
    if not os.path.isfile(args.data):
        log("[参数] 找不到数据文件：%s" % os.path.abspath(args.data))
        return EXIT_ARG

    # 先解析成执行计划；歧义先问，不启动 Origin
    try:
        job, spec, code = _prepare_with_prompt(on, args, spec, formats, log)
    except Exception as e:
        log("[参数/数据] %s" % e)
        if args.json:
            print(json.dumps({"ok": False, "stage": "prepare", "error": str(e)},
                             ensure_ascii=False))
        return EXIT_ARG
    if code != EXIT_OK:
        return code

    if args.dry_run:
        if args.json:
            slim = {k: job[k] for k in ("n_series", "plot_key", "plot_code",
                                        "journal", "column", "width_mm",
                                        "height_mm", "dpi_raster", "dpi_line",
                                        "formats")}
            slim["data"] = job["meta"].get("source")
            slim["rows"] = len(job["rows"])
            slim["warnings"] = job["data_checks"].get("warnings", [])
            print(json.dumps({"ok": True, "plan": slim}, ensure_ascii=False,
                             indent=2, default=str))
        else:
            _print_plan(job)
        return EXIT_OK

    try:
        if args.json:
            with contextlib.redirect_stdout(sys.stderr):
                p = on.NaturePlotter(visible=args.show, reuse=args.reuse)
        else:
            p = on.NaturePlotter(visible=args.show, reuse=args.reuse)
    except OriginSessionBusy as e:
        log("[会话保护] %s" % e)
        if args.json:
            print(json.dumps({"ok": False, "stage": "session", "error": str(e)},
                             ensure_ascii=False))
        return EXIT_ENV
    except Exception as e:
        log("[环境] %s" % e)
        if args.json:
            print(json.dumps({"ok": False, "stage": "env", "error": str(e)},
                             ensure_ascii=False))
        return EXIT_ENV

    try:
        with contextlib.redirect_stdout(sys.stderr):
            info = p.figure(
                data=args.data, spec=spec, out_root=args.out,
                project=args.project, name=args.name,
                dpi=args.dpi, formats=formats,
                journal=args.journal, column=args.column,
                width_mm=args.width, height_mm=args.height,
                allow_formula=args.allow_formula,
                new_project=not args.keep_project, sheet=args.sheet,
                legend_pos=args.legend_pos)
    except Exception as e:
        log("[FAIL] %s" % e)
        if args.json:
            print(json.dumps({"ok": False, "stage": "figure", "error": str(e)},
                             ensure_ascii=False))
        return EXIT_PLOT if not isinstance(e, (ValueError, FileNotFoundError)) else EXIT_ARG
    finally:
        if args.close:
            try:
                p.quit()
            except Exception:
                pass

    if args.json:
        print(json.dumps({"ok": bool(info["qa"]["ok"]), "info": info},
                         ensure_ascii=False, indent=2, default=str))
    else:
        print("\n完成：%s" % info["dir"])
        print("  曲线 %d 条 · plot=%d · 配色唯一 %d/%d%s · %.1f×%.1f mm"
              % (info["n_curves"], info["plot_code"], info["colors_unique"],
                 info["n_curves"],
                 "（像素核验）" if info.get("color_source") == "image" else "",
                 info["width_mm"], info["height_mm"]))
        if info.get("opju"):
            print("  主产物 opju  %s  (%.1f KB)"
                  % (info["opju"], os.path.getsize(info["opju"]) / 1024.0))
        for k, v in sorted(info["files"].items()):
            print("  %-4s %s" % (k, v))
        if info.get("opju_only"):
            print("  说明：--opju-only 只输出可编辑工程，未导图片")
        origin_qa.print_report(info["qa"])
    return EXIT_OK if info["qa"]["ok"] else EXIT_PLOT


def cmd_batch(args):
    import origin_nature as on
    from origin_plot import OriginSessionBusy

    log = (lambda *a, **k: print(*a, file=sys.stderr, **k)) if args.json else print
    manifest_path = os.path.abspath(args.manifest)
    try:
        with open(manifest_path, "r", encoding="utf-8-sig") as f:
            mf = json.load(f)
    except Exception as e:
        log("[参数] manifest 读取失败：%r" % e)
        return EXIT_ARG
    base = os.path.dirname(manifest_path)
    out_root = args.out or mf.get("out") or "out"
    if not os.path.isabs(out_root):
        out_root = os.path.join(base, out_root)
    project = args.project or mf.get("project") or "paper1"
    defaults = mf.get("defaults") or {}
    figures = mf.get("figures") or []
    if not figures:
        log("[参数] manifest 里没有 figures")
        return EXIT_ARG

    # 启动 Origin 前逐项预检，避免为确定失败的任务跑完整流程
    plans, bad, pending = [], 0, []
    for i, fig in enumerate(figures, 1):
        name = fig.get("name") or "Fig%d" % i
        data = fig.get("data") or ""
        if not os.path.isabs(data):
            data = os.path.join(base, data)
        spec = dict(defaults)
        if isinstance(fig.get("spec"), dict):
            spec.update(fig["spec"])
        elif isinstance(fig.get("spec"), str):
            head = "\n".join("%s: %s" % (k, v) for k, v in defaults.items()
                             if not str(k).startswith("_"))
            spec = (head + "\n" + fig["spec"]) if head else fig["spec"]
        if isinstance(fig.get("answers"), dict):
            spec = confirm.apply_answers(spec, fig["answers"])

        done = False
        answers = None
        for _ in range(4):
            try:
                on.prepare_job(data, spec, out_root, project, name,
                               allow_formula=args.allow_formula)
                plans.append({"name": name, "data": data, "spec": spec})
                done = True
                break
            except confirm.NeedsConfirmation as e:
                if answers is None and args.accept_defaults:
                    answers = dict(e.defaults)
                if answers:
                    spec = confirm.apply_answers(spec, answers)
                    answers = None
                    continue
                pending.append({"name": name, "questions": e.questions})
                plans.append({"name": name, "error": "needs_confirmation"})
                done = True
                break
            except Exception as e:
                bad += 1
                log("[预检失败] %s：%s" % (name, e))
                plans.append({"name": name, "error": str(e)})
                done = True
                break
        if not done:
            bad += 1
            plans.append({"name": name, "error": "confirmation_loop"})

    if pending:
        if args.json:
            print(json.dumps({"ok": False, "needs_confirmation": True,
                              "figures": pending}, ensure_ascii=False, indent=2))
        else:
            log("\n[需要确认] 以下图的数据信息不明确，未启动 Origin：")
            for item in pending:
                log("  %s" % item["name"])
                for q in item["questions"]:
                    log("    - %s" % q["prompt"])
            log("  在 manifest 的对应 figure 里补 sheet/x_col/y_cols/x/y/plot，"
                "或加 --accept-defaults。")
        return EXIT_CONFIRM
    if bad:
        if args.json:
            print(json.dumps({"ok": False, "stage": "prepare", "failed": bad},
                             ensure_ascii=False))
        return EXIT_ARG

    try:
        if args.json:
            with contextlib.redirect_stdout(sys.stderr):
                p = on.NaturePlotter(visible=args.show, reuse=args.reuse)
        else:
            p = on.NaturePlotter(visible=args.show, reuse=args.reuse)
    except OriginSessionBusy as e:
        log("[会话保护] %s" % e)
        if args.json:
            print(json.dumps({"ok": False, "stage": "session", "error": str(e)},
                             ensure_ascii=False))
        return EXIT_ENV
    except Exception as e:
        log("[环境] %s" % e)
        if args.json:
            print(json.dumps({"ok": False, "stage": "env", "error": str(e)},
                             ensure_ascii=False))
        return EXIT_ENV

    results, failed, skipped = [], 0, []
    stopped = False
    try:
        for i, plan in enumerate(plans, 1):
            name = plan["name"]
            if stopped:
                skipped.append(name)
                continue
            log("\n[%d/%d] %s" % (i, len(plans), name))
            fmts = ("opju",) if args.opju_only else args.formats
            try:
                with contextlib.redirect_stdout(sys.stderr):
                    info = p.figure(
                        data=plan["data"], spec=plan["spec"],
                        out_root=out_root, project=project, name=name,
                        formats=fmts, allow_formula=args.allow_formula,
                        legend_pos=args.legend_pos)
                ok = info["qa"]["ok"]
                log("  curves=%d colors=%d/%d qa=%s"
                    % (info["n_curves"], info["colors_unique"],
                       info["n_curves"], "PASS" if ok else "FAIL"))
                if not ok:
                    origin_qa.print_report(info["qa"])
                results.append({"name": name, "ok": ok, "dir": info["dir"],
                                "qa": info["qa"]["summary"]})
                if not ok:
                    failed += 1
                    if not args.continue_on_error:
                        stopped = True
            except Exception as e:
                failed += 1
                log("  [FAIL] %s" % e)
                results.append({"name": name, "ok": False, "error": str(e)})
                if not args.continue_on_error:
                    stopped = True
    finally:
        if args.close:
            try:
                p.quit()
            except Exception:
                pass

    summary = {"total": len(figures), "success": len([r for r in results if r["ok"]]),
               "failed": failed, "skipped": skipped, "results": results}
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print("\n批量完成：成功 %d / 共 %d，失败 %d，跳过 %d"
              % (summary["success"], summary["total"], failed, len(skipped)))
        if skipped:
            print("未执行：%s" % "、".join(skipped))
    return EXIT_OK if failed == 0 and not skipped else EXIT_BATCH


def cmd_verify(args):
    if not args.png and not args.tif:
        print("[参数] 至少提供 --png 或 --tif", file=sys.stderr)
        return EXIT_ARG
    rep = origin_qa.verify_files(
        png=args.png, tif=args.tif, width_mm=args.width_mm,
        height_mm=args.height_mm, dpi=args.dpi, tif_dpi=args.tif_dpi)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2, default=str))
    else:
        origin_qa.print_report(rep, title="文件核验")
        print("提示：文件级检查不验证曲线内容与数据正确性。")
    return EXIT_OK if rep["ok"] else EXIT_PLOT


# ---------------------------------------------------------------------------
# 参数
# ---------------------------------------------------------------------------

def build_parser():
    ap = argparse.ArgumentParser(
        prog="origin_kit",
        description="Origin 科研绘图自动化 · 命令行入口",
        epilog="环境体检先跑 doctor；出图前可加 --dry-run 只打印计划。")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("doctor", help="环境体检（不启动 Origin）")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("env", help="找可用 Python 解释器")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_env)

    p = sub.add_parser("init", help="生成 spec 模板与示例")
    p.add_argument("--dir", default="origin-work")
    p.add_argument("--name", default="Fig1")
    p.add_argument("--force", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("plot", help="单图出图")
    p.add_argument("--data", required=True)
    p.add_argument("--spec", default="", help="spec 文件或内联文本")
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    p.add_argument("--out", default="out")
    p.add_argument("--project", default="paper1")
    p.add_argument("--name", default="Fig1")
    p.add_argument("--journal", default=None)
    p.add_argument("--column", default=None)
    p.add_argument("--width", type=float, default=None, help="毫米")
    p.add_argument("--height", type=float, default=None, help="毫米")
    p.add_argument("--formats", default=None, help="png,tif,pdf,eps,opju")
    p.add_argument("--opju-only", action="store_true",
                   help="只输出可编辑 .opju，不导图片")
    p.add_argument("--dpi", type=int, default=None, help="覆盖 TIFF/线条 dpi")
    p.add_argument("--legend-pos", default=None,
                   choices=["outside-top", "top-right", "top-left",
                            "bottom-right", "bottom-left"])
    p.add_argument("--sheet", default=None, help="Excel 工作表名")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--json", action="store_true")
    p.add_argument("--show", action="store_true", help="显示 Origin 窗口")
    p.add_argument("--close", action="store_true", help="结束本任务启动的 Origin")
    p.add_argument("--reuse", action="store_true",
                   help="允许复用用户正在使用的 Origin 实例（会新建工程，未保存内容丢失）")
    p.add_argument("--keep-project", action="store_true",
                   help="不新建工程（会写入当前 Origin 工程）")
    p.add_argument("--allow-formula", action="store_true")
    p.add_argument("--interactive", action="store_true",
                   help="有歧义时在终端逐项询问")
    p.add_argument("--answers", default=None,
                   help="JSON 文件：{\"sheet\":..., \"x_col\":..., \"y_cols\":...}")
    p.add_argument("--accept-defaults", action="store_true",
                   help="显式接受歧义项的推荐默认值（会记录）")
    p.set_defaults(func=cmd_plot)

    p = sub.add_parser("batch", help="批量出图")
    p.add_argument("--manifest", required=True)
    p.add_argument("--out", default=None)
    p.add_argument("--project", default=None)
    p.add_argument("--formats", default=None)
    p.add_argument("--opju-only", action="store_true",
                   help="只输出可编辑 .opju，不导图片")
    p.add_argument("--legend-pos", default=None,
                   choices=["outside-top", "top-right", "top-left",
                            "bottom-right", "bottom-left"])
    p.add_argument("--continue-on-error", action="store_true")
    p.add_argument("--show", action="store_true")
    p.add_argument("--close", action="store_true")
    p.add_argument("--reuse", action="store_true")
    p.add_argument("--allow-formula", action="store_true")
    p.add_argument("--accept-defaults", action="store_true",
                   help="显式接受歧义项的推荐默认值")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_batch)

    p = sub.add_parser("verify", help="核验已有图片")
    p.add_argument("--png", default=None)
    p.add_argument("--tif", default=None)
    p.add_argument("--width-mm", type=float, default=None)
    p.add_argument("--height-mm", type=float, default=None)
    p.add_argument("--dpi", type=int, default=300)
    p.add_argument("--tif-dpi", type=int, default=600)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_verify)
    return ap


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    if not getattr(args, "cmd", None):
        ap.print_help()
        return EXIT_ARG
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
