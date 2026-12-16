# -*- coding: utf-8 -*-
"""
origin_config.py —— 环境探测、前置检查、输出物命名规范。

设计目标：消除脚本与文档对本机路径的硬编码，并保证前置检查**无副作用**。
优先级顺序（先命中先用）：
  1. 环境变量 ORIGIN_HOME / ORIGIN_EXE / ORIGIN_PYTHON
  2. Windows 注册表（HKEY_CLASSES_ROOT\\Origin.ApplicationSI\\CLSID）
  3. 常见安装目录扫描（Program Files / 各盘符 / 自定义目录）
  4. 全部失败 -> 抛出带修复指引的 OriginNotFoundError

对外接口：
  detect_origin()        -> dict 探测结果
  detect_python()        -> dict 当前解释器
  find_python_with_deps()-> list 可用解释器清单（env 子命令用）
  preflight()            -> dict 前置检查报告（可直接跑 python origin_config.py）
  ensure_ready()         -> 前置检查不过则抛错
  output_paths()         -> 标准输出物目录与命名
  default_spec_record()  -> 出图规格留档

重要：本模块**不会**启动或关闭 Origin。旧版 preflight 会 Dispatch 一次并
调用 app.Exit() 读版本号，可能在用户有未保存工程时直接关掉 Origin；现已改为
读取 exe 文件版本信息。
"""

from __future__ import annotations

import glob
import os
import re
import subprocess
import sys

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

MM_PER_INCH = 25.4
MILS_PER_MM = 1000.0 / 25.4          # Origin 页面尺寸单位：mil（1/1000 英寸）

VERSION = "3.3.0"
GENERATOR = "origin-automation"

# COM ProgID 候选，按优先级。ApplicationSI = 单实例，推荐。
PROGIDS = ("Origin.ApplicationSI", "Origin.Application")

# plotxy 编号（2026-10-21 在 OriginPro 2021 上逐号出图裁决，见 references/plot_codes.md）
PLOT_CODES = {
    200: "line",              # 折线
    201: "scatter",           # 散点（多系列共用颜色）
    202: "line_symbol",       # 线 + 符号（逐条配色可用，推荐）
    203: "column",            # 分组竖柱
    204: "area",              # 面积图（共用颜色）
    205: "stack_column",      # 堆叠竖柱
    206: "box",               # 箱线图
    215: "bar_h",             # 横向分组条图
}

# 逐条独立配色可用的编号
PER_COLOR_OK_CODES = (200, 202, 203, 205, 206, 215)

# 多系列下共用颜色的编号，禁止用于需要逐条区分的数据
FORBIDDEN_MULTI = (201, 204)

# expGraph 的 tr1.unit 取值（写错会把 Origin 拖死，见坑 2）
UNIT_INCH = 0
UNIT_CM = 1
UNIT_PIXEL = 2
UNIT_PAGE_RATIO = 3

# 导出安全上限：超过此像素数视为参数写错
MAX_SAFE_PIXELS = 80_000_000

# 页面几何：页边距（mm）。Origin 的 page.width/height 单位是 mil，
# 而 layer.left/top/width/height 是页面百分比，两者不可混用。
MARGINS_MM = {"left": 12.0, "right": 2.0, "top": 2.0, "bottom": 9.0}
MIN_PAGE_MM = {"width": 40.0, "height": 30.0}


class OriginNotFoundError(RuntimeError):
    """未找到可用的 Origin 安装。消息已含修复步骤。"""


class PreflightError(RuntimeError):
    """前置检查未通过。消息已含修复步骤。"""


# ---------------------------------------------------------------------------
# 环境探测
# ---------------------------------------------------------------------------

def _from_env():
    out = {}
    exe = os.environ.get("ORIGIN_EXE")
    if exe and os.path.isfile(exe):
        out["exe"] = exe
        out["home"] = os.path.dirname(exe)
        out["source"] = "env:ORIGIN_EXE"
        return out
    home = os.environ.get("ORIGIN_HOME")
    if home and os.path.isdir(home):
        # 先看 ORIGIN_HOME 本身就是安装目录，再看子目录
        direct = [os.path.join(home, "Origin64.exe"),
                  os.path.join(home, "Origin32.exe")]
        for cand in direct:
            if os.path.isfile(cand):
                out["exe"] = cand
                out["home"] = home
                out["source"] = "env:ORIGIN_HOME"
                return out
        for cand in glob.glob(os.path.join(home, "Origin*", "Origin*.exe")):
            if os.path.isfile(cand):
                out["exe"] = cand
                out["home"] = home
                out["source"] = "env:ORIGIN_HOME"
                return out
    return out


def _from_registry():
    if not sys.platform.startswith("win"):
        return {}
    try:
        import winreg
    except ImportError:
        return {}
    for progid in PROGIDS:
        try:
            key = winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "%s\\CLSID" % progid)
            clsid, _ = winreg.QueryValueEx(key, None)
            winreg.CloseKey(key)
            key2 = winreg.OpenKey(
                winreg.HKEY_CLASSES_ROOT, r"CLSID\%s\LocalServer32" % clsid)
            default, _ = winreg.QueryValueEx(key2, None)
            winreg.CloseKey(key2)
            default = default.strip('"')
            if os.path.isfile(default):
                return {"exe": default,
                        "home": os.path.dirname(default),
                        "clsid": clsid,
                        "source": "registry:%s" % progid}
        except OSError:
            continue
    return {}


def _from_scan():
    roots = []
    for drive in ("C:", "D:", "E:", "F:"):
        roots.extend([
            r"%s\Program Files\OriginLab" % drive,
            r"%s\Program Files (x86)\OriginLab" % drive,
            r"%s\OriginLab" % drive,
            r"%s\SCI software\OriginLab" % drive,
            r"%s\Software\OriginLab" % drive,
        ])
    pats = [os.path.join(r, "Origin*", "Origin*.exe") for r in roots]
    # 自定义安装路径（如 D:\app\origin）：只在名字含 Origin 的目录里找，
    # 深度最多两层，避免全盘遍历。
    for drive in ("C:", "D:", "E:", "F:"):
        pats.extend([
            os.path.join(drive + os.sep, "*", "Origin*", "Origin64.exe"),
            os.path.join(drive + os.sep, "*", "*", "Origin*", "Origin64.exe"),
        ])
    for p in pats:
        hits = [h for h in glob.glob(p) if os.path.isfile(h)]
        if hits:
            # 真实安装目录含 Themes 子目录；空壳残留目录没有
            real = [h for h in hits
                    if os.path.isdir(os.path.join(os.path.dirname(h), "Themes"))]
            pick = (real or hits)[0]
            return {"exe": pick,
                    "home": os.path.dirname(pick),
                    "source": "scan"}
    return {}


def detect_origin():
    """探测 Origin 安装位置。返回 dict，找不到抛 OriginNotFoundError。"""
    for fn in (_from_env, _from_registry, _from_scan):
        try:
            r = fn()
        except Exception:
            r = {}
        if r.get("exe"):
            r.setdefault("home", os.path.dirname(r["exe"]))
            r["exists"] = True
            return r
    raise OriginNotFoundError(
        "未找到 Origin 安装。修复方式（任选其一）：\n"
        "  1) 设环境变量指向可执行文件：\n"
        "       setx ORIGIN_EXE \"D:\\...\\Origin2021\\Origin64.exe\"\n"
        "  2) 若已安装但未注册 COM，用管理员 PowerShell 执行：\n"
        "       \"<安装目录>\\Origin64.exe\" /regserver\n"
        "  3) 确认安装目录含 Themes\\ 子目录（空壳残留目录会被跳过）\n"
        "已扫描 Program Files / 各盘符 OriginLab / SCI software 下的 Origin* 目录。")


def detect_python():
    """当前解释器信息。"""
    return {"exe": sys.executable,
            "source": "current",
            "version": "%d.%d.%d" % sys.version_info[:3]}


def _python_candidates():
    """常见 Windows Python 解释器路径（去重，当前解释器优先）。"""
    out = [sys.executable]
    local = os.environ.get("LOCALAPPDATA") or ""
    if local:
        out.extend(sorted(glob.glob(os.path.join(
            local, "Programs", "Python", "Python3*", "python.exe")), reverse=True))
    out.extend(sorted(glob.glob(r"C:\Python3*\python.exe"), reverse=True))
    out.extend(sorted(glob.glob(r"C:\Program Files\Python3*\python.exe"), reverse=True))
    seen, uniq = set(), []
    for p in out:
        if p and os.path.isfile(p) and p.lower() not in seen:
            seen.add(p.lower())
            uniq.append(p)
    return uniq


def find_python_with_deps(timeout=25):
    """扫描本机解释器，返回能 import pywin32 + numpy 的清单。

    每项：{"exe", "version", "ok", "missing", "detail"}
    只做 import 探测，不启动 Origin。
    """
    code = ("import sys;"
            "sys.stdout.write('%d.%d.%d\\n'%sys.version_info[:3]);"
            "missing=[]\n"
            "for m in ('win32com.client','numpy'):\n"
            "    try: __import__(m)\n"
            "    except Exception: missing.append(m)\n"
            "sys.stdout.write('MISSING:'+','.join(missing))\n")
    res = []
    for exe in _python_candidates():
        item = {"exe": exe, "version": "", "ok": False,
                "missing": [], "detail": ""}
        try:
            r = subprocess.run([exe, "-c", code], capture_output=True,
                               timeout=timeout, text=True,
                               encoding="utf-8", errors="replace")
            out = (r.stdout or "").strip().splitlines()
            if out:
                item["version"] = out[0].strip()
            miss = ""
            for line in out:
                if line.startswith("MISSING:"):
                    miss = line[len("MISSING:"):]
            item["missing"] = [m for m in miss.split(",") if m]
            item["ok"] = r.returncode == 0 and not item["missing"]
            if r.returncode != 0 and not item["detail"]:
                item["detail"] = (r.stderr or "")[-160:]
        except Exception as e:
            item["detail"] = repr(e)[:120]
        res.append(item)
    return res


# ---------------------------------------------------------------------------
# 前置检查（无副作用）
# ---------------------------------------------------------------------------

def _file_version(exe):
    """读取 exe 文件版本与产品名，不启动 Origin。"""
    info = {"file_version": "", "product": ""}
    if not sys.platform.startswith("win"):
        return info
    try:
        import win32api
    except ImportError:
        return info
    try:
        raw = win32api.GetFileVersionInfo(exe, "\\")
        ms, ls = raw.get("FileVersionMS"), raw.get("FileVersionLS")
        if ms is not None and ls is not None:
            info["file_version"] = "%d.%d.%d.%d" % (
                ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)
    except Exception:
        pass
    try:
        import win32api
        trans = win32api.GetFileVersionInfo(exe, r"\VarFileInfo\Translation")
        if trans:
            lang, cp = trans[0]
            base = r"\StringFileInfo\%04x%04x" % (lang, cp)
            for key in ("ProductName", "ProductVersion"):
                try:
                    v = win32api.GetFileVersionInfo(exe, base + "\\" + key)
                    if key == "ProductName":
                        info["product"] = str(v)
                except Exception:
                    pass
    except Exception:
        pass
    return info


def running_origin_pids():
    """正在运行的 Origin64.exe PID 列表。空列表表示没有进程。

    注意：tasklist 在中文 Windows 上输出 GBK/CP936，必须显式指定编码，
    否则 reader 线程抛 UnicodeDecodeError 后会被误判成「干净」。
    """
    if not sys.platform.startswith("win"):
        return []
    last = None
    for enc in ("gbk", "mbcs", "utf-8"):
        try:
            r = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq Origin64.exe",
                 "/FO", "CSV", "/NH"],
                capture_output=True, timeout=20,
                encoding=enc, errors="replace", text=True)
            pids = re.findall(r'"Origin64\.exe","(\d+)"', r.stdout or "",
                              flags=re.I)
            return pids
        except Exception as e:
            last = e
    raise PreflightError(
        "无法执行 tasklist 探测 Origin 进程（%r）。请手动执行 "
        "tasklist /FI \"IMAGENAME eq Origin64.exe\" 确认。" % (last,))


# 兼容旧名
_stale_origin_pids = running_origin_pids


def visible_origin_pids(pids=None):
    """在给定 Origin PID 中，找出**有可见顶层窗口**的那些。

    用途：区分「用户正开着的 Origin」与「后台残留的 COM 服务器」。
    后者（-Embedding 孤儿进程）没有窗口、没人操作，却会让
    Dispatch 附加到它，从而把出图完全堵死。判定为后台实例时可以安全接管。

    探测失败时保守返回空列表的**反面**：抛给调用方按「可能是活动实例」处理。
    """
    if not sys.platform.startswith("win"):
        return []
    if pids is None:
        pids = running_origin_pids()
    wanted = set(int(p) for p in pids if str(p).isdigit())
    if not wanted:
        return []
    try:
        import win32gui
        import win32process
    except Exception:
        # 没有 pywin32 就无法判定；按「全部可能是活动实例」返回，保持保守。
        return sorted(wanted)

    found = set()

    def _cb(hwnd, _):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid in wanted:
                # 无标题的隐藏辅助窗口不算「用户在用的窗口」
                if win32gui.GetWindowText(hwnd).strip():
                    found.add(pid)
        except Exception:
            pass
        return True

    try:
        win32gui.EnumWindows(_cb, None)
    except Exception:
        return sorted(wanted)
    return sorted(found)


def preflight(verbose=True):
    """完整前置检查，返回 {"ok", "checks", "origin", "python"}。

    status: PASS / WARN / FAIL。只有 FAIL 会阻止执行。
    本函数不启动 Origin，也不关闭 Origin。
    """
    checks = []

    def add(name, status, detail):
        checks.append({"name": name, "status": status, "detail": detail})

    if sys.platform.startswith("win"):
        add("platform", "PASS", "Windows")
    else:
        add("platform", "FAIL",
            "COM 自动化仅支持 Windows；当前 %s。macOS/Linux 请改用 "
            "originpro Python 包或 matplotlib。" % sys.platform)

    py = detect_python()
    if sys.version_info >= (3, 9):
        add("python", "PASS", "%s（%s）" % (py["version"], py["source"]))
    elif sys.version_info >= (3, 8):
        add("python", "WARN", "%s 可用，但建议 3.9+" % py["version"])
    else:
        add("python", "FAIL", "需 Python >= 3.9，当前 %s" % py["version"])

    for mod, why, hint in (
            ("win32com.client", "COM 驱动", "pip install pywin32"),
            ("numpy", "数值处理", "pip install numpy")):
        try:
            __import__(mod)
            add("dep:" + mod.split(".")[0], "PASS", why)
        except ImportError:
            add("dep:" + mod.split(".")[0], "FAIL", "缺 %s —— %s" % (why, hint))

    try:
        import PIL
        from PIL import Image  # noqa
        add("dep:Pillow", "PASS", PIL.__version__)
    except ImportError:
        add("dep:Pillow", "FAIL",
            "缺 Pillow：像素门禁无法执行。pip install 'Pillow<14'"
            "（Pillow>=14 移除了 im.getdata）")

    try:
        import openpyxl  # noqa
        add("dep:openpyxl", "PASS", openpyxl.__version__)
    except ImportError:
        add("dep:openpyxl", "WARN", "读 .xlsx 需要：pip install openpyxl")

    o = None
    try:
        o = detect_origin()
        add("origin_install", "PASS", "%s（%s）" % (o["exe"], o["source"]))
    except OriginNotFoundError as e:
        add("origin_install", "FAIL", str(e).splitlines()[0])

    if o:
        v = _file_version(o["exe"])
        label = v.get("product") or "Origin"
        ver = v.get("file_version") or ""
        if ver:
            add("origin_version", "PASS", "%s（文件版本 %s）" % (label, ver))
        else:
            add("origin_version", "WARN",
                "读不到文件版本；首次使用请先跑 scripts/origin_plot.py 自检")
        if not o["exe"].lower().endswith("origin64.exe"):
            add("binary", "WARN",
                "探测到 %s；本 skill 仅在 Origin64.exe 上实测。"
                % os.path.basename(o["exe"]))
        else:
            add("binary", "PASS", "Origin64.exe")

    try:
        pids = running_origin_pids()
    except PreflightError as e:
        add("origin_process", "WARN", str(e))
    else:
        if pids:
            add("origin_process", "PASS",
                "检测到 Origin64.exe（PID=%s），但能否安全使用要看是否附加到活动实例："
                "出图时会实测 PID 变化——拿到新实例就正常出图，"
                "只有附加到正在使用的实例才会拒绝（可用 --reuse 强制复用）。"
                % ",".join(pids))
        else:
            add("origin_process", "PASS", "无运行中的 Origin 进程")

    ok = all(c["status"] != "FAIL" for c in checks)
    rep = {"ok": ok, "checks": checks, "origin": o, "python": py}
    if verbose:
        _print_report(rep)
    return rep


def _print_report(rep):
    icon = {"PASS": "[PASS]", "WARN": "[WARN]", "FAIL": "[FAIL]"}
    print("=" * 70)
    print("Origin 自动化 · 前置检查")
    print("=" * 70)
    for c in rep["checks"]:
        print("%-6s %-18s %s" % (icon[c["status"]], c["name"], c["detail"]))
    print("-" * 70)
    print("结论：%s" % ("静态依赖检查通过；COM 连接与实际出图未在此步验证"
                        if rep["ok"] else "存在 FAIL 项，先按提示修复"))
    print("=" * 70)


def ensure_ready():
    """前置检查，有 FAIL 则抛 PreflightError。"""
    rep = preflight(verbose=True)
    if not rep["ok"]:
        bad = [c for c in rep["checks"] if c["status"] == "FAIL"]
        raise PreflightError("前置检查未通过（%d 项 FAIL）：%s"
                             % (len(bad), "；".join(c["name"] for c in bad)))
    return rep


# ---------------------------------------------------------------------------
# 输出物命名与存放规范
# ---------------------------------------------------------------------------

NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,39}$")
_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL",
                 *("COM%d" % i for i in range(1, 10)),
                 *("LPT%d" % i for i in range(1, 10))}


def validate_project_name(project):
    """校验项目名。允许中文与空格，但拒绝路径穿越和 Windows 非法名。"""
    if not project or not isinstance(project, str):
        raise ValueError("project 不能为空")
    name = project.strip()
    if name in (".", ".."):
        raise ValueError("project 不能是 '.' 或 '..'")
    if name != project:
        raise ValueError("project 首尾不能有空白：%r" % project)
    if any(c in name for c in '<>:"/\\|?*'):
        raise ValueError("project 含 Windows 非法字符：%r" % project)
    if any(ord(c) < 32 for c in name):
        raise ValueError("project 含控制字符：%r" % project)
    if name.endswith(".") or name.endswith(" "):
        raise ValueError("project 不能以点或空格结尾：%r" % project)
    stem = name.split(".")[0].upper()
    if stem in _WIN_RESERVED:
        raise ValueError("project 是 Windows 保留名：%r" % project)
    if len(name) > 80:
        raise ValueError("project 过长（>80 字符）")
    return name


def _ensure_inside(root, target):
    root_abs = os.path.abspath(root)
    target_abs = os.path.abspath(target)
    try:
        common = os.path.commonpath([root_abs, target_abs])
    except ValueError:
        raise ValueError("路径跨盘符，无法校验：%s" % target)
    if os.path.normcase(common) != os.path.normcase(root_abs):
        raise ValueError("输出路径越出 out_root：%s" % target_abs)
    return target_abs


def output_paths(out_root, project, fig_id, create=False):
    """标准输出物路径。<out_root>/<project>/<fig_id>/…

    fig_id 须匹配 ^[A-Za-z][A-Za-z0-9_-]{0,39}$。
    project 允许中文，但拒绝 `..`、路径分隔符、Windows 保留名。
    """
    for nm, v in (("out_root", out_root), ("project", project), ("fig_id", fig_id)):
        if not v or not isinstance(v, str):
            raise ValueError("%s 不能为空" % nm)
    if not NAME_RE.match(fig_id):
        raise ValueError(
            "fig_id 非法：%r。须以字母开头，仅含字母数字下划线连字符，长度 1-40"
            "（例：Fig1、Fig2b、FigS3）。禁止空格与中文。" % fig_id)
    proj = validate_project_name(project)
    root = os.path.abspath(out_root)
    fig_dir = _ensure_inside(root, os.path.join(root, proj, fig_id))
    data_dir = _ensure_inside(root, os.path.join(root, proj, "_data"))
    probe_dir = _ensure_inside(root, os.path.join(root, proj, "probe"))
    if create:
        for d in (fig_dir, data_dir, probe_dir):
            os.makedirs(d, exist_ok=True)
    res = {
        "root": root,
        "project_dir": os.path.join(root, proj),
        "fig_dir": fig_dir,
        "data_dir": data_dir,
        "probe_dir": probe_dir,
        "opju": os.path.join(fig_dir, fig_id + ".opju"),
        "spec": os.path.join(fig_dir, fig_id + ".spec.json"),
        "spec_text": os.path.join(fig_dir, fig_id + ".spec"),
        "qa": os.path.join(fig_dir, fig_id + ".qa.json"),
        "run_dir": os.path.join(fig_dir, "_runs"),
    }
    for ext in ("png", "tif", "pdf", "eps", "svg"):
        res[ext] = os.path.join(fig_dir, "%s.%s" % (fig_id, ext))
    return res


def default_spec_record(fig_id, *, data_path=None, spec=None, width="single",
                        n_curves=None, note="", extra=None):
    """出图规格留档（.spec.json）。"""
    rec = {
        "fig_id": fig_id,
        "generated_by": GENERATOR,
        "generator_version": VERSION,
        "data_source": data_path or "",
        "spec": spec if isinstance(spec, dict) else {"raw": spec or ""},
        "width": width,
        "n_curves": n_curves,
        "note": note,
    }
    if extra:
        rec.update(extra)
    return rec


if __name__ == "__main__":
    try:
        rep = preflight(verbose=True)
        sys.exit(0 if rep["ok"] else 1)
    except PreflightError as e:
        print("\n[FAIL] %s" % e)
        sys.exit(1)
