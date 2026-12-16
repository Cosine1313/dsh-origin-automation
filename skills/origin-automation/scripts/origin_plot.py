# -*- coding: utf-8 -*-
"""
origin_plot.py —— Origin COM 自动化底层封装。

环境依赖：pywin32、numpy。读 Excel 另需 openpyxl，核验图另需 Pillow。
所有路径经 origin_config 探测，不硬编码本机盘符。

设计红线（违反即静默失败）
--------------------------
1. 出图前**必须**先 `win -a <book>;` 激活工作表。不激活时 plotxy 返回 True
   但数据从未进入图形页，导出的是上一张旧图。见 verify_plot()。
2. 多曲线 plotxy 的 iy 必须是**双括号**：`iy:=((1,2),(1,3))`。
3. 验证出图成功的**唯一**可靠方法是查 FindGraphLayer("").DataPlots.Count。
4. 页面尺寸用 `page.width/height`，单位 **mil**（1/1000 英寸）；
   图层几何 `layer.left/top/width/height` 是**页面百分比**。
   把毫米当英寸写进 layer.width 会把图层压成一条竖线（2.x 的真实故障）。
5. 逐条配色走 SetNumProp("color", 0x01000000|(B<<16)|(G<<8)|R)。
6. expGraph 的分辨率在 tr2.<fmt>.dotsperinch，不在 tr1。
7. 绘图数据禁止取自 openpyxl 写入的公式列。

用法::

    from origin_plot import OriginPlotter
    with OriginPlotter(visible=False) as op:
        op.new_project()
        op.new_workbook("B1")
        op.write_table(headers, rows, book="B1")
        op.set_col_types(["X"] + ["Y"] * n, book="B1")
        op.plot_multi(range(2, n + 2), kind="line_symbol", book="B1", expect=n)
        op.set_page(89, 60)
        op.set_text_sizes(7, 7, 7)
        op.export("E:/out", "Fig1", "png", dpi=300, width_inch=3.5)
"""

from __future__ import annotations

import glob
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import origin_config as cfg

# 图型编号（2026-10-21 逐号出图裁决，见 references/plot_codes.md）
PLOT_LINE = 200
PLOT_SCATTER = 201
PLOT_LINE_SYMBOL = 202
PLOT_COLUMN = 203
PLOT_AREA = 204
PLOT_STACK_COLUMN = 205
PLOT_BOX = 206
PLOT_BAR_H = 215

PLOT_BY_NAME = {
    "line": PLOT_LINE,
    "scatter": PLOT_SCATTER,
    "line_symbol": PLOT_LINE_SYMBOL,
    "line+symbol": PLOT_LINE_SYMBOL,
    "line_clean": PLOT_LINE,
    "column": PLOT_COLUMN,
    "bar": PLOT_BAR_H,
    "bar_h": PLOT_BAR_H,
    "box": PLOT_BOX,
}

# 多系列下共用颜色的编号
FORBIDDEN_MULTI = set(cfg.FORBIDDEN_MULTI)

# wks.colN.type 取值
COL_TYPE_Y = 1
COL_TYPE_YERR = 2
COL_TYPE_DISREGARD = 3
COL_TYPE_X = 4
COL_TYPE_Z = 5

# Origin 的 line.width 数值与磅值的换算（2026-10-21 实测标定：
# 1 单位 ≈ 0.66 pt；默认值 40 是枚举码，不是 26 pt，切勿直接沿用）
PT_PER_LW_UNIT = 0.66


class PlotFailed(RuntimeError):
    """出图/导出未生效。消息含排查方向。"""


class OriginSessionBusy(PlotFailed):
    """已有 Origin 实例在运行，且未显式允许复用。"""


def classify_session(pids_before, pids_after, visible_pids, reuse=False):
    """判定这次连接到的 Origin 实例是否可以安全用于出图。

    返回 (verdict, detail)：
      "new"   —— 拿到了全新实例（Dispatch 后出现新 PID），可安全 NewProject。
      "adopt" —— 附加到后台残留实例（无可见窗口），接管后可用。
      "busy"  —— 附加到用户可见的活动实例，拒绝（除非 reuse）。

    抽成纯函数是为了能离线测：真实 COM 环境无法在单元测试里复现这三种情形。
    """
    before = [str(p) for p in (pids_before or [])]
    after = [str(p) for p in (pids_after or [])]
    new_pids = [p for p in after if p not in before]

    if new_pids:
        return "new", {"new_pids": new_pids, "pid": new_pids[0]}
    if not before:
        # 连接前无进程、连接后也无新 PID：仍视为我们启动的实例。
        return "new", {"new_pids": [], "pid": None}

    visible = [str(p) for p in (visible_pids if visible_pids is not None
                                else before)]
    if reuse:
        return "new", {"new_pids": [], "pid": before[0], "forced_reuse": True}
    if not visible:
        # 后台残留的 COM 服务器：没有窗口、没人操作，接管是安全的。
        return "adopt", {"new_pids": [], "pid": before[0]}
    return "busy", {"new_pids": [], "pid": visible[0], "visible_pids": visible}


def _classify_com_error(err):
    """把常见 COM 错误翻译成可操作的提示，不一律建议 taskkill。"""
    text = repr(err)
    if "-2147024891" in text or "Access is denied" in text or "拒绝访问" in text:
        return ("COM 访问被拒绝（0x80070005）。通常是权限上下文不一致："
                "Origin 以管理员启动、当前 Python 不是，或反之。"
                "请用同一权限级别重启 Origin 与终端，再试。")
    if "Invalid class string" in text or "800401F3" in text:
        return ("COM 未注册（0x800401F3）。用管理员 PowerShell 执行 "
                "\"<安装目录>\\Origin64.exe\" /regserver。")
    if "Server execution failed" in text or "80080005" in text:
        return ("COM 服务器启动失败（0x80080005）。先手动打开 Origin 一次，"
                "完成许可/更新弹窗后再试。")
    if "Call was rejected by callee" in text or "80010001" in text:
        return ("Origin 正忙或弹出了模态对话框（0x80010001）。"
                "切到 Origin 窗口处理弹窗后重试。")
    return "原始错误：%r" % err


def pt_to_line_width(pt):
    """磅值 -> Origin line.width 数值。"""
    return max(0.3, round(float(pt) / PT_PER_LW_UNIT, 2))


class OriginPlotter:
    """Origin COM 会话封装。

    安全性以「实测拿到的是哪种实例」为准，而不是「有没有 Origin64.exe」：

    * Dispatch 后出现新 PID -> 全新实例，NewProject 不影响任何人，直接放行。
    * 附加到已有实例、但该实例没有可见窗口 -> 后台残留的 COM 服务器
      （`-Embedding` 孤儿进程），没人操作、没有可丢失的编辑内容，安全接管。
    * 附加到已有实例、且它有可见窗口 -> 用户正开着，NewProject 会清空未保存
      内容，默认拒绝；显式传 reuse=True 才允许复用。

    这样既不会因残留进程让 skill 完全不可用，也不会清掉用户工程。
    """

    def __init__(self, visible=False, connect_timeout=None, do_preflight=True,
                 reuse=False):
        if do_preflight:
            cfg.ensure_ready()

        self._pids_before = cfg.running_origin_pids()
        # 先按「无进程」乐观假设；连接后再用 PID 差集校正。
        self.started_by_us = not self._pids_before
        self._new_pids = []

        if connect_timeout is None:
            connect_timeout = int(os.environ.get("ORIGIN_CONNECT_TIMEOUT", "30"))

        import pythoncom
        import win32com.client as win32
        pythoncom.CoInitialize()
        self._connected = False
        self._exe = None
        t0 = time.time()
        last = None
        while time.time() - t0 < connect_timeout:
            for progid in cfg.PROGIDS:
                try:
                    t1 = time.time()
                    self.app = win32.Dispatch(progid)
                    dt = time.time() - t1
                    if not self._looks_alive():
                        raise RuntimeError(
                            "Dispatch 返回但读不到应用名（疑似残留死存根，%.2fs）" % dt)
                    self._progid = progid
                    self._cold_ms = int(dt * 1000)
                    self._connected = True
                    try:
                        self._exe = self.app.Path
                    except Exception:
                        self._exe = None
                    break
                except Exception as e:
                    last = e
                    # 权限/未注册类错误重试无意义，直接失败
                    if any(k in repr(e) for k in ("-2147024891", "800401F3",
                                                  "Access is denied", "拒绝访问")):
                        break
            if self._connected:
                break
            time.sleep(2)
        if not self._connected:
            raise cfg.OriginNotFoundError(
                "无法连接 Origin（阶段：COM 连接；ProgID: %s；等待 %.0f 秒）。\n%s"
                % (", ".join(cfg.PROGIDS), connect_timeout,
                   _classify_com_error(last)))

        # --- 实测判定：拿到的是新实例、后台残留实例，还是用户的活动实例？ ---
        try:
            pids_after = cfg.running_origin_pids()
        except Exception:
            pids_after = self._pids_before
        self._new_pids = [p for p in pids_after if p not in self._pids_before]

        if not self._new_pids and self._pids_before:
            try:
                visible = cfg.visible_origin_pids(self._pids_before)
            except Exception:
                visible = self._pids_before   # 判定失败时保守当作活动实例
        else:
            visible = []

        verdict, detail = classify_session(
            self._pids_before, pids_after, visible, reuse=reuse)
        self.session_verdict = verdict
        self.session_detail = detail
        self._adopted_stale = verdict == "adopt"
        # new/adopt 都算「这个实例归本次任务管」，结束时由我们关闭。
        self.started_by_us = verdict in ("new", "adopt") or not self._pids_before

        if verdict == "busy":
            raise OriginSessionBusy(
                "Origin 正在使用中（可见窗口 PID=%s）。继续出图会 NewProject "
                "清空当前未保存的工程，因此默认拒绝。\n"
                "请先保存并关闭 Origin 后重试；或显式传 reuse=True / --reuse "
                "（会新建工程，当前工程内容丢失）。"
                % ",".join(detail.get("visible_pids") or self._pids_before))

        try:
            self.app.Visible = 1 if visible else 0
        except Exception:
            pass

    def _looks_alive(self):
        """只读检查连接的是活实例。**不调用 NewProject**（会清空用户工程）。"""
        try:
            name = self.app.Name
            return bool(name)
        except Exception:
            return False

    # -- 上下文管理 --------------------------------------------------------
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def quit(self, force=False):
        """结束 Origin。默认只关闭本任务启动的实例，避免误关用户会话。"""
        if not self.started_by_us and not force:
            return False
        try:
            self.app.Exit()
            return True
        except Exception:
            return False

    # -- 基础 --------------------------------------------------------------
    def run(self, ltl):
        """执行单行 LabTalk。"""
        return self.app.Execute(ltl)

    def var(self, name):
        return self.app.LTVar(name)

    def svar(self, name):
        return self.app.LTStr(name)

    def set_checked(self, name, value):
        """写属性并读回，返回 (ok, readback)。用于确认样式真的生效。"""
        self.run("%s = %s;" % (name, value))
        try:
            got = self.var(name)
        except Exception:
            return False, None
        if isinstance(got, (int, float)) and isinstance(value, (int, float)):
            return abs(float(got) - float(value)) < 0.51, got
        return got is not None, got

    # -- 数据 --------------------------------------------------------------
    def new_project(self):
        """新建工程。会清空当前工程，调用方必须先确认会话可复用。"""
        try:
            self.app.NewProject()
            return True
        except Exception as e:
            raise PlotFailed("NewProject 失败：%r" % e)

    def activate(self, name):
        """按工作簿**短名**激活。返回 True；失败抛错，不静默继续。"""
        if not name:
            return True
        safe = str(name).replace(" ", "")
        ok = self.run("win -a %s;" % safe)
        if not ok:
            raise PlotFailed(
                "激活工作簿失败：win -a %s 返回 False。"
                "Origin 的 newbook name:= 设置的是长名，短名通常是 Book1；"
                "请用 new_workbook() 的返回值作为短名。" % name)
        return True

    def new_workbook(self, name=None):
        """新建工作簿，返回**短名**（如 Book1）。

        `newbook name:=X` 里的 X 在 Origin 里是长名，`win -a X` 会失败；
        后续操作必须用短名。这里读取 page.name$ 拿短名。
        """
        r = self.run("newbook;")
        if not r:
            raise PlotFailed("newbook 执行失败")
        short = self.svar("page.name$")
        if not short:
            ws = self.active_sheet()
            short = getattr(ws, "Name", "") if ws is not None else ""
        if not short:
            raise PlotFailed("newbook 后读不到工作簿短名")
        if name:
            safe = str(name).replace('"', "'")
            self.run('page.longname$ = "%s";' % safe)
        self.activate(short)
        return short

    def active_sheet(self):
        return self.app.FindWorksheet("")

    def write_data(self, rows, book=None, missing="gap"):
        """写入行优先二维列表，保持行号对齐。

        缺失值写 NaN（Origin 显示为缺失，保留行位置），**不按列压缩**。
        旧版把每列的 None 单独删掉，会让后续行整体上移，造成 X–Y 错配。
        """
        import math
        if book:
            self.activate(book)
        ws = self.active_sheet()
        if ws is None:
            raise PlotFailed(
                "active_sheet() 返回 None。先用 new_workbook() 并把返回的短名传进来。")
        ncol = max((len(r) for r in rows), default=0)
        nrow = len(rows)
        if nrow == 0 or ncol == 0:
            raise PlotFailed("没有可写入的数据")
        for c in range(ncol):
            col = []
            for i, r in enumerate(rows):
                v = r[c] if c < len(r) else None
                if v is None or (isinstance(v, str) and not v.strip()):
                    col.append(float("nan"))
                    continue
                try:
                    f = float(v)
                except (TypeError, ValueError):
                    raise PlotFailed(
                        "第 %d 行第 %d 列不是数值：%r。"
                        "缺失请留空，非法文本请先清洗。" % (i + 1, c + 1, v))
                col.append(f if math.isfinite(f) else float("nan"))
            if all(math.isnan(v) for v in col):
                raise PlotFailed("第 %d 列全为空，无法绘图" % (c + 1))
            ws.SetData(col, 0, c)
        return ncol

    def write_columns(self, cols, book=None):
        if book:
            self.activate(book)
        ws = self.active_sheet()
        if ws is None:
            raise PlotFailed("active_sheet() 返回 None，见 write_data 说明。")
        for c, data in enumerate(cols):
            vals = [float("nan") if v is None else float(v) for v in data]
            ws.SetData(vals, 0, c)
        return len(cols)

    def set_column_names(self, names, book=None):
        """把表头写进列长名（lname），图例与箱线图标签会直接用它。"""
        if book:
            self.activate(book)
        asked = 0
        ok = 0
        for i, nm in enumerate(names, start=1):
            if not nm:
                continue
            asked += 1
            safe = str(nm).replace('"', "'")
            if self.run('wks.col%d.lname$ = "%s";' % (i, safe)):
                ok += 1
        if asked and ok < asked:
            raise PlotFailed("列名写入失败 %d/%d 列" % (asked - ok, asked))
        return ok

    def write_table(self, headers, rows, book=None):
        """写数据 + 列长名。推荐入口。"""
        n = self.write_data(rows, book=book)
        self.set_column_names(headers, book=book)
        return n

    def set_col_types(self, types, book=None):
        """types: ["X","Y","Y"] 或数字常量。"""
        if book:
            self.activate(book)
        m = {"X": COL_TYPE_X, "Y": COL_TYPE_Y, "YE": COL_TYPE_YERR,
             "Z": COL_TYPE_Z, "N": COL_TYPE_DISREGARD}
        parts = []
        for i, t in enumerate(types, start=1):
            v = m.get(t, t) if isinstance(t, str) else t
            parts.append("wks.col%d.type=%d;" % (i, v))
        if not self.run(" ".join(parts)):
            raise PlotFailed("设置列类型失败")
        return True

    # -- 绘图（带校验）-----------------------------------------------------
    def _wait_plots(self, expect=None, timeout=3.0):
        t0 = time.time()
        n = 0
        while time.time() - t0 < timeout:
            n = self.dataplot_count()
            if expect is None or n >= expect:
                return n
            time.sleep(0.05)
        return n

    def plot(self, iy, kind=PLOT_LINE_SYMBOL, new_layer=True, book=None,
             expect=None):
        """单/多曲线绘图，内部先激活工作表并校验结果。"""
        if isinstance(kind, str):
            kind = PLOT_BY_NAME[kind]
        n_multi = iy.count("(")
        if n_multi > 2 and kind in FORBIDDEN_MULTI:
            raise PlotFailed(
                "plot=%d 在多系列下共用颜色（GetNumProp 只读回 1 个唯一值），"
                "无法逐条着色。多系列折线请用 plot=%d（line_symbol）。"
                % (kind, PLOT_LINE_SYMBOL))

        if book:
            self.activate(book)
        ok = self.run("plotxy iy:=%s plot:=%d%s;"
                      % (iy, kind, " ogl:=[<new>]" if new_layer else ""))
        n = self._wait_plots(expect)
        if not ok:
            raise PlotFailed(
                "plotxy 返回 False（预期 %s 条，实际 %d 条）。"
                "检查 iy 列号是否超出范围、是否正确激活工作表。"
                % (expect, n))
        if expect is not None and n != expect:
            raise PlotFailed(
                "出图未生效：预期 %d 条曲线，实际 DataPlots.Count=%d。\n"
                "排查：① 工作表是否已激活（用 new_workbook 返回的短名）；"
                "② 多曲线 iy 是否用双括号 ((1,2),(1,3))。"
                % (expect, n))
        return n

    def plot_multi(self, y_cols, kind=PLOT_LINE_SYMBOL, book=None,
                   x_col=1, expect=None):
        """给 Y 列号列表，自动生成双括号 iy 并校验。"""
        if isinstance(kind, str):
            kind = PLOT_BY_NAME[kind]
        if len(y_cols) > 1 and kind in FORBIDDEN_MULTI:
            raise PlotFailed(
                "plot=%d 多系列会共用颜色，请改用 %d（line_symbol）。"
                % (kind, PLOT_LINE_SYMBOL))
        iy = "(" + ",".join("(%d,%d)" % (x_col, c) for c in y_cols) + ")"
        return self.plot(iy, kind=kind, book=book, expect=expect)

    def dataplot_count(self):
        gl = self.app.FindGraphLayer("")
        return 0 if gl is None else gl.DataPlots.Count

    def verify_plot(self, expect):
        n = self.dataplot_count()
        if n != expect:
            raise PlotFailed("出图校验失败：预期 %d 条，实际 %d。" % (expect, n))
        return n

    # -- 页面几何 ----------------------------------------------------------
    def set_page(self, width_mm, height_mm, margins_mm=None):
        """设置页面尺寸与图层占比。

        page.width/height：mil（整数）
        layer.*：页面百分比
        返回 requested / applied / readback 三组值，门禁只信 readback。
        """
        import math
        w_req = float(width_mm)
        h_req = float(height_mm)
        if not (math.isfinite(w_req) and math.isfinite(h_req)):
            raise ValueError("页面宽高必须是有限数值")
        if w_req < cfg.MIN_PAGE_MM["width"]:
            raise ValueError("页面宽 %.1f mm 小于下限 %.1f mm"
                             % (w_req, cfg.MIN_PAGE_MM["width"]))
        if h_req < cfg.MIN_PAGE_MM["height"]:
            raise ValueError("页面高 %.1f mm 小于下限 %.1f mm"
                             % (h_req, cfg.MIN_PAGE_MM["height"]))
        m = dict(cfg.MARGINS_MM)
        if margins_mm:
            m.update(margins_mm)
        w, h = w_req, h_req
        # 边距不能吃掉整页
        for k, frac in (("left", 0.35), ("right", 0.35), ("top", 0.35), ("bottom", 0.45)):
            m[k] = min(float(m[k]), w * frac if k in ("left", "right") else h * frac)

        # Origin 10.x/2025b+ 默认 @PHKAR=1：*设置 page.height 时*会按当前宽高比
        # 反算 page.width，于是 `page.width = W; page.height = H;` 里的 W 被改掉
        # （实测 89x60mm 被夹成 84.58x59.99mm，宽高比恰为 √2）。
        # 两道保险：
        #   1) 无条件关掉 @PHKAR（不读回：LTVar 对 "@xxx" 可能返回空，早期版本
        #      就是被 `if phkar_old not in (None, "")` 挡掉才失效的）；
        #   2) 万一锁没关掉，退化为「先写 height 再写 width」——锁只作用于
        #      "set height"，最后写 width 不会再被反算。
        # 用完恢复默认值 1（SystemVariables.xml 记录 default=1）。
        w_mil = int(round(w * cfg.MILS_PER_MM))
        h_mil = int(round(h * cfg.MILS_PER_MM))
        locked_off = False
        try:
            self.run("@PHKAR = 0;")
            locked_off = True
        except Exception:
            locked_off = False
        try:
            ok1 = self.run("page.width = %d; page.height = %d;" % (w_mil, h_mil))
            got = self.page_size()
            if abs(got.get("width_mm", 0) - w) > 0.5:
                # 锁没关掉：改成 height 先、width 后
                ok1 = self.run("page.height = %d; page.width = %d;"
                               % (h_mil, w_mil)) or ok1
        finally:
            if locked_off:
                try:
                    self.run("@PHKAR = 1;")
                except Exception:
                    pass
        left = m["left"] / w * 100.0
        right = m["right"] / w * 100.0
        top = m["top"] / h * 100.0
        bottom = m["bottom"] / h * 100.0
        ok2 = self.run("layer.left = %.2f; layer.top = %.2f;" % (left, top))
        ok3 = self.run("layer.width = %.2f; layer.height = %.2f;"
                       % (100.0 - left - right, 100.0 - top - bottom))
        self.run("doc -uw;")
        readback = self.page_size()
        return {
            "requested": {"width_mm": w_req, "height_mm": h_req},
            "applied": {"width_mm": w, "height_mm": h},
            "readback": readback,
            "width_mm": readback.get("width_mm", w),
            "height_mm": readback.get("height_mm", h),
            "ok": bool(ok1 and ok2 and ok3 and readback),
            "layer_pct": {"left": left, "top": top,
                          "width": 100.0 - left - right,
                          "height": 100.0 - top - bottom},
        }

    def page_size(self):
        """读回页面尺寸（mil）并换算毫米。"""
        try:
            w = float(self.var("page.width"))
            h = float(self.var("page.height"))
        except Exception:
            return {}
        return {"width_mil": w, "height_mil": h,
                "width_mm": w / cfg.MILS_PER_MM,
                "height_mm": h / cfg.MILS_PER_MM}

    # -- 轴与版式 ----------------------------------------------------------
    def set_axis_titles(self, x=None, y=None, z=None):
        if x:
            self.run('label -xl "%s";' % str(x).replace('"', "'"))
        if y:
            self.run('label -yl "%s";' % str(y).replace('"', "'"))
        if z:
            self.run('label -zl "%s";' % str(z).replace('"', "'"))

    def set_axis_rotation(self, x_deg=None, y_deg=None):
        """设置轴标题旋转角。横向条图需要把底部标题转回水平。"""
        done = {}
        if x_deg is not None:
            ok, v = self.set_checked("xb.rotate", float(x_deg))
            done["x"] = {"ok": ok, "read": v, "requested": x_deg}
        if y_deg is not None:
            ok, v = self.set_checked("yl.rotate", float(y_deg))
            done["y"] = {"ok": ok, "read": v, "requested": y_deg}
        return done

    def set_scale(self, axis, frm=None, to=None, log=False):
        if frm is not None:
            self.run("layer.%s.from = %s;" % (axis, frm))
        if to is not None:
            self.run("layer.%s.to = %s;" % (axis, to))
        if log:
            self.run("layer.%s.type = 2;" % axis)

    def remove_legend(self):
        """删除图例对象，并验证确实消失。

        `legend -r;` 在箱线图上会重建一个统计图例，而不是删除。必须 Destroy。
        """
        gl = self.app.FindGraphLayer("")
        if gl is None:
            return {"ok": True, "removed": 0, "remaining": 0}
        objs = gl.GraphObjects
        legends = [objs(i) for i in range(objs.Count) if objs(i).Name == "Legend"]
        removed = 0
        for o in legends:
            try:
                o.Destroy()
                removed += 1
            except Exception:
                pass
        self.run("doc -uw;")
        gl2 = self.app.FindGraphLayer("")
        remain = 0
        if gl2 is not None:
            o2 = gl2.GraphObjects
            remain = sum(1 for i in range(o2.Count) if o2(i).Name == "Legend")
        return {"ok": remain == 0, "removed": removed, "remaining": remain}

    def set_text_sizes(self, axis_title_pt=None, tick_pt=None, legend_pt=None,
                       legend=True):
        """设置各级字号并返回**读回值**；legend=False 时真正删除图例。"""
        done = {}

        def _pair(name, v1, v2, target):
            ok = bool(v1[0] and v2[0])
            done[name] = {"requested": target, "ok": ok,
                          "read": v1[1] if ok else None,
                          "read_y": v2[1]}

        if axis_title_pt:
            _pair("axis_title",
                  self.set_checked("xb.fsize", float(axis_title_pt)),
                  self.set_checked("yl.fsize", float(axis_title_pt)),
                  float(axis_title_pt))
        if tick_pt:
            _pair("tick",
                  self.set_checked("layer.x.label.pt", float(tick_pt)),
                  self.set_checked("layer.y.label.pt", float(tick_pt)),
                  float(tick_pt))
        if legend:
            if legend_pt:
                ok, v = self.set_checked("legend.fsize", float(legend_pt))
                done["legend"] = {"requested": float(legend_pt), "ok": ok,
                                  "read": v}
        else:
            rep = self.remove_legend()
            done["legend"] = {"requested": "removed", "ok": rep["ok"],
                              "read": rep}
        return done

    def set_font(self, family="Arial"):
        """把图内所有文字设为指定字体，返回索引与逐项读回。

        坑：LabTalk 的 font 属性是**数字索引**，直接写字符串不会生效。
        必须用 font() 函数取索引：`xb.font = font(Arial);`
        """
        fam = re.sub(r"[^A-Za-z0-9 _-]", "", str(family or "Arial")).strip() or "Arial"
        self.run("oaFontIdx = font(%s);" % fam)
        try:
            idx = int(self.var("oaFontIdx"))
        except Exception:
            idx = 0
        if idx <= 1:
            raise PlotFailed(
                "字体 %r 在本机不可用（font() 返回 %s）。"
                "请换 Arial / Helvetica，或在 Origin 里确认该字体已安装。" % (fam, idx))
        readback = {}
        for prop in ("xb.font", "yl.font",
                     "layer.x.label.font", "layer.y.label.font",
                     "legend.font"):
            self.run("%s = oaFontIdx;" % prop)
            try:
                readback[prop] = int(self.var(prop))
            except Exception:
                readback[prop] = None
        # 轴标题/图例之外还有 TITLE、XT、YR 等文字对象，逐个覆盖
        gl = self.app.FindGraphLayer("")
        has_legend = False
        if gl is not None:
            objs = gl.GraphObjects
            for i in range(objs.Count):
                o = objs(i)
                if o.Name == "Legend":
                    has_legend = True
                try:
                    if o.Text:
                        o.SetNumProp("font", idx)
                except Exception:
                    pass
        self.run("doc -uw;")
        bad = [k for k, v in readback.items()
               if v != idx and not (k == "legend.font" and not has_legend)]
        return {"index": idx, "readback": readback, "ok": not bad,
                "mismatch": bad}

    def format_title(self, pt=None, left_mm=12.0, top_mm=1.5):
        """图内标题：字号与轴标题一致，放到页面上方留白处。

        Origin 的 TITLE 对象默认 22 pt、位于页面底部，会压住 X 轴；
        直接放左上角又会压住 Y 轴顶端刻度，所以左边距与图层左边对齐。
        """
        gl = self.app.FindGraphLayer("")
        if gl is None:
            return False
        objs = gl.GraphObjects
        for i in range(objs.Count):
            o = objs(i)
            if o.Name != "TITLE":
                continue
            try:
                if pt:
                    o.SetNumProp("fsize", float(pt))
                o.Left = int(round(left_mm * cfg.MILS_PER_MM))
                o.Top = int(round(top_mm * cfg.MILS_PER_MM))
                self.run("doc -uw;")
                return True
            except Exception:
                return False
        return False

    def place_legend(self, position="top-right", pad_mm=2.0, top_mm=2.0):
        """定位图例并检查四边是否都在页面内。

        position: top-right / top-left / bottom-right / bottom-left / outside-top
        outside-top 用于把图例放到图层上方留白，避免盖住数据。
        """
        if position not in ("top-right", "top-left", "bottom-right",
                            "bottom-left", "outside-top"):
            raise ValueError("未知图例位置：%r" % position)
        try:
            pw = float(self.var("page.width"))
            ph = float(self.var("page.height"))
            lw = float(self.var("legend.width"))
            lh = float(self.var("legend.height"))
        except Exception:
            return {"ok": False, "error": "读不到页面或图例尺寸"}
        pad = pad_mm * cfg.MILS_PER_MM
        if position in ("top-right", "outside-top"):
            left = pw - lw - pad
        else:
            left = pad
        if position.startswith("top") or position == "outside-top":
            top = top_mm * cfg.MILS_PER_MM
        else:
            top = ph - lh - pad
        left = int(round(max(0, left)))
        top = int(round(max(0, top)))
        self.run("legend.left = %d; legend.top = %d;" % (left, top))
        self.run("doc -uw;")
        box = self.legend_box()
        left = box.get("left", left)
        top = box.get("top", top)
        lw = box.get("width", lw)
        lh = box.get("height", lh)
        right, bottom = left + lw, top + lh
        inside = (left >= 0 and top >= 0 and right <= pw + 2 and bottom <= ph + 2)
        return {"ok": inside, "position": position,
                "left_mil": left, "top_mil": top,
                "width_mil": lw, "height_mil": lh,
                "right_mil": right, "bottom_mil": bottom,
                "page_width_mil": pw, "page_height_mil": ph,
                "inside": inside}

    def legend_box(self):
        out = {}
        for k in ("legend.left", "legend.top", "legend.width", "legend.height"):
            try:
                out[k.split(".")[1]] = float(self.var(k))
            except Exception:
                pass
        return out

    def set_props(self, props):
        failed = {}
        for k, v in props.items():
            self.run("%s = %s;" % (k, v))
            try:
                if self.var(k) is None:
                    failed[k] = "readback None"
            except Exception as e:
                failed[k] = repr(e)[:80]
        return failed

    def get_props(self, names):
        out = {}
        for n in names:
            try:
                out[n] = self.var(n)
            except Exception as e:
                out[n] = "ERR:%s" % repr(e)[:60]
        return out

    def project_tree(self, options=0):
        return self.app.GetDataTree(options)

    # -- 逐曲线样式 -------------------------------------------------------
    @staticmethod
    def rgb_to_prop(r, g, b):
        """0x01 | B<<16 | G<<8 | R（字节序 BGR）。"""
        return 0x01000000 | (b << 16) | (g << 8) | r

    def set_curve_colors(self, colors, line_width=None, symbol_size=None,
                         symbol_kinds=None):
        """逐条设置线宽/符号/颜色。颜色最后写，兼容旧行为。

        line_width : 磅值（内部换算成 Origin 数值）
        """
        gl = self.app.FindGraphLayer("")
        if gl is None:
            raise PlotFailed("未找到图形图层，请先出图。")
        cols = list(colors)
        if not cols:
            raise PlotFailed("colors 为空。")
        n = gl.DataPlots.Count
        lw = pt_to_line_width(line_width) if line_width else None
        for i in range(n):
            dp = gl.DataPlots(i)
            if lw is not None:
                try:
                    dp.SetNumProp("line.width", lw)
                except Exception:
                    pass
            if symbol_size is not None:
                try:
                    dp.SetNumProp("symbol.size", symbol_size)
                except Exception:
                    pass
            if symbol_kinds:
                try:
                    dp.SetNumProp("symbol.kind", symbol_kinds[i % len(symbol_kinds)])
                except Exception:
                    pass
            r, g, b = cols[i % len(cols)]
            dp.SetNumProp("color", self.rgb_to_prop(r, g, b))
        self.run("doc -uw;")
        return n

    def read_curve_colors(self):
        gl = self.app.FindGraphLayer("")
        if gl is None:
            return []
        out = []
        for i in range(gl.DataPlots.Count):
            try:
                out.append(int(gl.DataPlots(i).GetNumProp("color")))
            except Exception:
                out.append(None)
        return out

    def read_curve_styles(self):
        """读回每条曲线的颜色/线宽/符号大小/符号形状，供 QA 使用。"""
        gl = self.app.FindGraphLayer("")
        if gl is None:
            return []
        out = []
        for i in range(gl.DataPlots.Count):
            dp = gl.DataPlots(i)
            item = {}
            for k in ("color", "line.width", "symbol.size", "symbol.kind"):
                try:
                    item[k] = dp.GetNumProp(k)
                except Exception:
                    item[k] = None
            out.append(item)
        return out

    # -- 导出（带像素数保护）----------------------------------------------
    def export(self, out_dir, filename, fmt="png", dpi=300,
               width_inch=3.2, unit=cfg.UNIT_INCH, keep_size=False,
               verify=True):
        """导出当前活动图。fmt: png/tif/jpg/eps/pdf/emf/svg/ai。"""
        out_dir = os.path.abspath(out_dir)
        os.makedirs(out_dir, exist_ok=True)
        fmt = fmt.lower()
        raster = fmt in ("png", "tif", "tiff", "jpg", "jpeg",
                         "bmp", "gif", "pcx", "tga", "psd")
        use_dpi = dpi or 300

        if not keep_size and width_inch and unit == cfg.UNIT_INCH:
            ps = self.page_size()
            aspect = (ps.get("height_mm", 0) / ps.get("width_mm", 1)
                      if ps.get("width_mm") else 0.8)
            px_w = int(width_inch * use_dpi) if raster else 0
            px_h = int(width_inch * use_dpi * aspect) if raster else 0
            if raster and px_w * px_h > cfg.MAX_SAFE_PIXELS:
                raise PlotFailed(
                    "预估像素数 %d×%d = %.1f 亿，超过安全上限 %d。"
                    "最常见原因：把 dpi 误填进 width_inch。"
                    % (px_w, px_h, px_w * px_h / 1e8, cfg.MAX_SAFE_PIXELS))

        start_ts = time.time() - 1.0
        head = 'expGraph type:=%s path:="%s" filename:="%s" overwrite:=1' % (
            fmt, out_dir.replace("/", "\\"), filename)
        if keep_size:
            head += " keepsize:=1"
        elif width_inch is not None:
            head += " tr1.unit:=%d tr1.width:=%s" % (unit, width_inch)
        if raster and dpi:
            key = "tif" if fmt in ("tif", "tiff") else fmt
            head += " tr2.%s.dotsperinch:=%d" % (key, dpi)
        ok = self.run(head + ";")

        ext = "tif" if fmt in ("tif", "tiff") else fmt
        path = os.path.join(out_dir, "%s.%s" % (filename, ext))
        if verify:
            if not ok:
                raise PlotFailed("expGraph 返回 False，导出未执行：%s" % path)
            if not os.path.exists(path):
                raise PlotFailed(
                    "导出未生成文件：%s。\n"
                    "排查：① expGraph 导出的是最新创建图窗，每图应「建→绘→导」一次走完；"
                    "② 图是否真的出了（先 verify_plot）。" % path)
            if os.path.getmtime(path) < start_ts:
                raise PlotFailed(
                    "导出文件是旧的（mtime 早于本次运行）：%s。"
                    "拒绝把上一轮产物当成本次成功证据。" % path)
            if os.path.getsize(path) < 512:
                raise PlotFailed(
                    "导出文件仅 %d 字节，几乎必然是空白图：%s。"
                    % (os.path.getsize(path), path))
        return path

    def export_set(self, out_dir, base, dpi=600, width_inch=3.5,
                   formats=("png", "tif", "pdf", "eps")):
        """导出整套：PNG 300dpi、TIFF 用指定 dpi、矢量不带 dpi。"""
        res = {}
        for fmt in formats:
            fmt = fmt.lower()
            if fmt in ("tif", "tiff"):
                use = dpi
            elif fmt in ("png", "jpg", "jpeg"):
                use = min(300, int(dpi))
            else:
                use = None
            res[fmt] = self.export(out_dir, base, fmt, dpi=use,
                                   width_inch=width_inch)
        return res

    # -- 保存 / 载入 -------------------------------------------------------
    def save_project(self, path, verify=True):
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        ext = os.path.splitext(path)[1].lower()
        start_ts = time.time() - 1.0
        if ext == ".opj":
            r = self.run('save -dij "%s";' % path)
        else:
            r = self.run('save -di "%s";' % path)
        if verify:
            bad = path + ".oggu"
            if os.path.exists(bad) and not os.path.exists(path):
                raise PlotFailed(
                    "工程保存失败：检测到 %s（save -i 的产物）。必须用 save -di。"
                    % os.path.basename(bad))
            if not r:
                raise PlotFailed("save -di 返回 False，工程未保存：%s" % path)
            if not os.path.exists(path):
                raise PlotFailed("工程未落盘：%s。确认目录可写。" % path)
            if os.path.getmtime(path) < start_ts:
                raise PlotFailed("工程文件是旧的（mtime 早于本次运行）：%s" % path)
        return r

    def load_project(self, path, readonly=False):
        if not os.path.exists(path):
            raise PlotFailed("工程不存在：%s" % path)
        return self.app.Load(path, readonly)

    def clear_dir(self, d):
        os.makedirs(d, exist_ok=True)
        n = 0
        for f in glob.glob(os.path.join(d, "*")):
            try:
                os.remove(f)
                n += 1
            except OSError:
                pass
        return n


# ---------------------------------------------------------------------------
# 自检：python origin_plot.py
# ---------------------------------------------------------------------------
def _selftest():
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_selftest")
    with OriginPlotter(visible=False) as op:
        try:
            print("Origin:", op.app.Name,
                  "| connect %sms" % getattr(op, "_cold_ms", "?"))
            op.new_project()
            op.clear_dir(out)
            book = op.new_workbook("SelfTest")
            headers = ["Time", "Signal"]
            rows = [[i, i * 2.0] for i in range(1, 6)]
            op.write_table(headers, rows, book=book)
            op.set_col_types(["X", "Y"], book=book)
            n = op.plot_multi([2], kind="line_symbol", book=book, expect=1)
            print("curves  :", n)
            op.set_axis_titles(x="Time (min)", y="Signal (a.u.)")
            geom = op.set_page(89, 60)
            sizes = op.set_text_sizes(7, 7, 7)
            print("page    :", geom)
            print("sizes   :", sizes)
            png = op.export(out, "selftest", "png", dpi=300,
                            width_inch=89 / 25.4)
            print("png     :", png, os.path.getsize(png), "bytes")
            proj = os.path.join(out, "selftest.opju")
            op.save_project(proj)
            print("opju    :", os.path.exists(proj), os.path.getsize(proj), "bytes")
            op.new_project()
            op.load_project(proj)
            print("reload  : graph=%d wks=%d"
                  % (op.app.GraphPages.Count, op.app.WorksheetPages.Count))
        finally:
            op.quit()


if __name__ == "__main__":
    _selftest()
