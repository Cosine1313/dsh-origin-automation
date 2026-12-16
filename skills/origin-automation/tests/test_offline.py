# -*- coding: utf-8 -*-
"""离线回归测试：不启动 Origin。

运行：
    python -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))

import origin_config as cfg
import origin_confirm as confirm
import origin_nature as on
import origin_qa as qa


class TestPathSafety(unittest.TestCase):
    def test_project_dotdot_rejected(self):
        with self.assertRaises(ValueError):
            cfg.output_paths(tempfile.gettempdir(), "..", "Fig1")

    def test_project_separator_rejected(self):
        with self.assertRaises(ValueError):
            cfg.output_paths(tempfile.gettempdir(), "a/b", "Fig1")

    def test_project_reserved_rejected(self):
        with self.assertRaises(ValueError):
            cfg.output_paths(tempfile.gettempdir(), "CON", "Fig1")

    def test_chinese_project_ok(self):
        d = tempfile.mkdtemp()
        paths = cfg.output_paths(d, "论文图", "Fig1")
        self.assertTrue(paths["fig_dir"].startswith(os.path.abspath(d)))

    def test_fig_id_invalid(self):
        with self.assertRaises(ValueError):
            cfg.output_paths(tempfile.gettempdir(), "p", "123bad")


class TestDataValidation(unittest.TestCase):
    def test_missing_is_warning_not_error(self):
        rep = on.validate_data(["X", "Y"], [[1, 10], [2, None], [3, 30]],
                               {"plot": "line_symbol"})
        self.assertFalse(rep["errors"])
        self.assertTrue(any("空值" in w for w in rep["warnings"]))

    def test_nan_rejected(self):
        rep = on.validate_data(["X", "Y"], [[1, float("nan")], [2, 3]],
                               {"plot": "line_symbol"})
        self.assertTrue(any("非有限" in e for e in rep["errors"]))

    def test_single_point_line_rejected(self):
        rep = on.validate_data(["X", "Y"], [[1, 5]], {"plot": "line_symbol"})
        self.assertTrue(rep["errors"])

    def test_single_point_scatter_ok(self):
        rep = on.validate_data(["X", "Y"], [[1, 5]], {"plot": "scatter"})
        self.assertFalse([e for e in rep["errors"] if "有效数值" in e])

    def test_log_negative_rejected(self):
        rep = on.validate_data(["X", "Y"], [[1, -1], [2, 2]], {"plot": "line",
                                                              "logy": True})
        self.assertTrue(any("对数" in e for e in rep["errors"]))


class TestPrepareJob(unittest.TestCase):
    def _csv(self, text):
        f = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False,
                                        encoding="utf-8")
        f.write(text)
        f.close()
        return f.name

    def test_width_with_unit_rejected(self):
        p = self._csv("x,y\n1,2\n2,3\n")
        with self.assertRaises(ValueError):
            on.prepare_job(p, "width: 89mm\nx: X (a.u.)\ny: Y (a.u.)\nplot: line_symbol",
                           tempfile.mkdtemp(), "p", "Fig1")

    def test_dpi_explicit_wins(self):
        p = self._csv("x,y\n1,2\n2,3\n")
        job = on.prepare_job(p, "dpi: 600\nx: X (a.u.)\ny: Y (a.u.)\nplot: line_symbol",
                             tempfile.mkdtemp(), "p", "Fig1", dpi=1200)
        self.assertEqual(job["dpi_line"], 1200)
        self.assertEqual(job["dpi_raster"], 300)

    def test_colors_too_few_rejected(self):
        p = self._csv("x,a,b,c,d,e\n1,1,2,3,4,5\n2,2,3,4,5,6\n")
        with self.assertRaises(ValueError):
            on.prepare_job(p, "colors: gray\nx: X (a.u.)\ny: Y (a.u.)\nplot: line_symbol",
                           tempfile.mkdtemp(), "p", "Fig1")

    def test_formats_explicit_wins(self):
        p = self._csv("x,y\n1,2\n2,3\n")
        job = on.prepare_job(p, "formats: png,tif\nx: X (a.u.)\ny: Y (a.u.)\nplot: line_symbol",
                             tempfile.mkdtemp(), "p", "Fig1",
                             formats=("png",))
        self.assertEqual(job["formats"], ("png",))

    def test_ambiguous_axes_must_confirm(self):
        p = self._csv(",A,B\n1,10,20\n2,12,22\nMean,11,21\n")
        with self.assertRaises(confirm.NeedsConfirmation) as cm:
            on.prepare_job(p, "", tempfile.mkdtemp(), "p", "Fig1")
        ids = [q["id"] for q in cm.exception.questions]
        self.assertIn("x_col", ids)
        self.assertIn("x_title", ids)
        self.assertIn("plot", ids)
        self.assertIn("data_range", ids)

    def test_answers_resolve_and_drop_summary(self):
        p = self._csv(",A,B\n1,10,20\n2,12,22\nMean,11,21\n")
        answers = {"x_col": 1, "x_title": "Time (min)",
                   "y_title": "Signal (a.u.)", "plot": "line_symbol",
                   "data_range": "drop"}
        spec = confirm.apply_answers("", answers)
        job = on.prepare_job(p, spec, tempfile.mkdtemp(), "p", "Fig1")
        self.assertEqual(len(job["rows"]), 2)
        self.assertEqual(job["headers"], ["C1", "A", "B"])

    def test_drop_keeps_label_rows_and_removes_only_summary(self):
        """drop_suspect 只删表尾统计，不能把分类标签行一起删掉。

        回归：过去 `_select_data` 删「所有含文本的行」，而确认问题只把
        Mean/SD 列进 suspect，用户选「排除」后整张表被清空。
        """
        p = self._csv(",A,B\nControl,1.2,2.31\nDrug-1,3.4,4.12\n"
                      "Drug-2,2.85,3.09\nMean,2.48,3.17\nSD,1.11,0.91\n")
        answers = {"x_col": "__row__", "x_title": "Sample",
                   "y_title": "Response (a.u.)", "plot": "column",
                   "data_range": "drop"}
        spec = confirm.apply_answers("", answers)
        job = on.prepare_job(p, spec, tempfile.mkdtemp(), "p", "Fig1")
        self.assertEqual(len(job["rows"]), 3, "应保留 3 行真实数据")
        self.assertEqual(job["headers"], ["Row", "A", "B"])

    def test_drop_question_names_only_summary_rows(self):
        """确认问题报出的行号，必须与 drop 真正删掉的行号一致。"""
        p = self._csv(",A,B\nControl,1.2,2.31\nDrug-1,3.4,4.12\n"
                      "Mean,2.48,3.17\nSD,1.11,0.91\n")
        headers, rows, meta = on.read_table(p)
        questions, _ = confirm.detect(headers, rows, meta, {})
        q = [x for x in questions if x["id"] == "data_range"]
        self.assertEqual(len(q), 1)
        # 只应点名第 4、5 行（Mean / SD），不应点名 Control / Drug-1
        self.assertIn("4", q[0]["prompt"])
        self.assertIn("5", q[0]["prompt"])
        self.assertNotIn("2、", q[0]["prompt"])

    def test_drop_never_empties_table(self):
        """全是分类标签时，drop 不能静默产出空图。

        可以是「报错」也可以是「要求确认」，但绝不能返回一份 0 行的计划。
        """
        p = self._csv(",A,B\nControl,1.2,2.31\nDrug-1,3.4,4.12\n")
        spec = ("x: Sample\ny: Response (a.u.)\nx_col: 1\ny_cols: 2,3\n"
                "plot: column\ndrop_suspect: true\n")
        try:
            job = on.prepare_job(p, spec, tempfile.mkdtemp(), "p", "Fig1")
        except (ValueError, confirm.NeedsConfirmation):
            return
        self.assertGreater(len(job["rows"]), 0, "drop 把整张表清空了")

    def test_multi_sheet_must_confirm(self):
        import openpyxl
        d = tempfile.mkdtemp()
        p = os.path.join(d, "multi.xlsx")
        wb = openpyxl.Workbook()
        wb.active.title = "S1"
        wb.active.append(["X", "Y"])
        wb.active.append([1, 2])
        ws2 = wb.create_sheet("S2")
        ws2.append(["X", "Y"])
        ws2.append([1, 3])
        wb.save(p)
        with self.assertRaises(confirm.NeedsConfirmation) as cm:
            on.prepare_job(p, "x: X (a.u.)\ny: Y (a.u.)\nplot: line_symbol",
                           tempfile.mkdtemp(), "p", "Fig1")
        self.assertEqual(cm.exception.questions[0]["id"], "sheet")


class TestQA(unittest.TestCase):
    def test_no_input_fails(self):
        rep = qa.verify_files()
        self.assertFalse(rep["ok"])

    def test_non_rgb_png_fails(self):
        from PIL import Image
        d = tempfile.mkdtemp()
        p = os.path.join(d, "gray.png")
        Image.new("L", (100, 100), 128).save(p)
        rep = qa.verify_files(png=p)
        self.assertFalse(rep["ok"])
        self.assertTrue(any(c["name"] == "png_rgb" and c["status"] == "FAIL"
                            for c in rep["checks"]))

    def test_bad_tiff_geometry_fails(self):
        from PIL import Image
        d = tempfile.mkdtemp()
        p = os.path.join(d, "bad.tif")
        Image.new("RGB", (20, 20), "white").save(p, dpi=(600, 72))
        rep = qa.verify_files(tif=p, width_mm=89, height_mm=60, tif_dpi=600)
        self.assertFalse(rep["ok"])
        names = {c["name"] for c in rep["checks"] if c["status"] == "FAIL"}
        self.assertIn("tif_dpi", names)
        self.assertIn("tif_physical", names)

    def test_snapshot_nan_blank(self):
        d = tempfile.mkdtemp()
        p = on._write_data_snapshot(d, "T", ["X", "Y"],
                                    [[1, 10], [2, float("nan")], [3, 30]])
        with open(p, encoding="utf-8-sig") as f:
            text = f.read()
        self.assertIn("2,\n", text)


class TestPalettePixelEvidence(unittest.TestCase):
    """配色核验：Origin 10.x 的 color 读回不可靠，改用导出像素做第二证据。"""

    WONG = [(230, 159, 0), (86, 180, 233), (0, 158, 115)]

    def _draw(self, colors):
        from PIL import Image, ImageDraw
        d = tempfile.mkdtemp()
        p = os.path.join(d, "fig.png")
        im = Image.new("RGB", (900, 600), "white")
        draw = ImageDraw.Draw(im)
        for k, color in enumerate(colors):
            draw.line([(80, 100 + k * 120), (820, 200 + k * 120)],
                      fill=color, width=4)
        im.save(p)
        return p

    def test_palette_hits_counts_each_distinct_color(self):
        p = self._draw(self.WONG)
        rep = qa._palette_hits(p, self.WONG)
        self.assertEqual(rep["hits"], 3)
        self.assertEqual(rep["verifiable"], 3)

    def test_palette_hits_detects_shared_color(self):
        p = self._draw([self.WONG[0]] * 3)
        rep = qa._palette_hits(p, self.WONG)
        self.assertEqual(rep["hits"], 1)

    def test_dark_colors_are_not_verifiable(self):
        # 纯黑与坐标轴/文字同色，像素上无法区分，不应算作"未命中"
        p = self._draw([(0, 0, 0), self.WONG[1]])
        rep = qa._palette_hits(p, [(0, 0, 0), self.WONG[1]])
        self.assertIn(0, rep["unverifiable"])
        self.assertEqual(rep["verifiable"], 1)
        self.assertEqual(rep["hits"], 1)

    def _audit_info(self, png, **over):
        info = {
            "n_curves": 3, "n_series_expected": 3, "plot_code": 202,
            "width_mm": 89.0, "height_mm": 60.0,
            "page": {"width_mm": 89.0, "height_mm": 60.0},
            "files": {"png": png}, "legend_on": False,
            "x_label": "Time (s)", "y_label": "Intensity (a.u.)",
            "font_sizes": {}, "palette": self.WONG,
        }
        info.update(over)
        return info

    def test_com_readback_low_but_pixels_prove_colors(self):
        p = self._draw(self.WONG)
        rep = qa.audit(self._audit_info(p, colors_unique=1,
                                        color_source="image"), {})
        colors = [c for c in rep["checks"] if c["name"] == "colors"]
        self.assertEqual(colors[0]["status"], "PASS")
        self.assertIn("像素", colors[0]["detail"])

    def test_com_readback_ok_still_passes(self):
        p = self._draw(self.WONG)
        rep = qa.audit(self._audit_info(p, colors_unique=3,
                                        color_source="com"), {})
        colors = [c for c in rep["checks"] if c["name"] == "colors"]
        self.assertEqual(colors[0]["status"], "PASS")

    def test_shared_color_still_fails(self):
        # 真反例：三条曲线同一颜色，像素证据也只有 1 种 -> 必须 FAIL
        p = self._draw([self.WONG[0]] * 3)
        rep = qa.audit(self._audit_info(p, colors_unique=1,
                                        color_source="com"), {})
        colors = [c for c in rep["checks"] if c["name"] == "colors"]
        self.assertEqual(colors[0]["status"], "FAIL")


class TestPageAspectLock(unittest.TestCase):
    """Origin 默认 @PHKAR=1：写 page.height 时会按宽高比反算 page.width。

    实测 89x60mm 被夹成 84.58x59.99mm（宽高比 √2），并连带让导出图被放大到
    63.1mm 高。这里用假 app 复现该行为，验证 set_page 的两道保险。
    """

    class FakeApp(object):
        """最小 LabTalk 解释器：只认 page.width/height 与 @PHKAR。"""

        def __init__(self, phkar_locked=True, ltvar_raises=True):
            self.w_mil = 3504.0     # 89mm 默认页面
            self.h_mil = 2362.0     # 60mm
            self.phkar = 1 if phkar_locked else 0
            self.ltvar_raises = ltvar_raises
            self.executed = []

        def LTVar(self, name):
            # 真实 Origin 上 LTVar("@PHKAR") 读不到 -> 旧代码的 if 被跳过
            if self.ltvar_raises and name.startswith("@"):
                raise RuntimeError("LTVar cannot read %r" % name)
            if name == "page.width":
                return self.w_mil
            if name == "page.height":
                return self.h_mil
            if name == "@PHKAR":
                return self.phkar
            raise RuntimeError("unknown var %r" % name)

        def Execute(self, ltl):
            self.executed.append(ltl)
            for stmt in [s.strip() for s in ltl.split(";") if s.strip()]:
                if stmt.startswith("@PHKAR"):
                    self.phkar = int(float(stmt.split("=")[1]))
                    continue
                if stmt.startswith("page."):
                    key, val = stmt.split("=")
                    key, val = key.strip(), float(val.strip())
                    if key == "page.height":
                        if self.phkar:
                            # 保持宽高比：按当前比例反算宽度
                            ratio = self.w_mil / self.h_mil
                            self.h_mil = val
                            self.w_mil = val * ratio
                        else:
                            self.h_mil = val
                    elif key == "page.width":
                        if self.phkar:
                            ratio = self.h_mil / self.w_mil
                            self.w_mil = val
                            self.h_mil = val * ratio
                        else:
                            self.w_mil = val
                    continue
            return 0

    def _plotter(self, **kw):
        p = on.NaturePlotter.__new__(on.NaturePlotter)
        p.app = self.FakeApp(**kw)
        return p

    def test_lock_on_still_lands_exact_size(self):
        # 锁开着（PHKAR=1）也必须拿到 89x60，而不是 84.58x59.99
        p = self._plotter(phkar_locked=True)
        geom = p.set_page(89.0, 60.0)
        self.assertAlmostEqual(geom["readback"]["width_mm"], 89.0, delta=0.2)
        self.assertAlmostEqual(geom["readback"]["height_mm"], 60.0, delta=0.2)
        self.assertNotIn("export_size_mismatch", geom)

    def test_lock_off_lands_exact_size(self):
        p = self._plotter(phkar_locked=False)
        geom = p.set_page(89.0, 60.0)
        self.assertAlmostEqual(geom["readback"]["width_mm"], 89.0, delta=0.2)
        self.assertAlmostEqual(geom["readback"]["height_mm"], 60.0, delta=0.2)

    def test_phkar_restored_after_write(self):
        p = self._plotter(phkar_locked=True)
        p.set_page(89.0, 60.0)
        # 用完必须恢复默认 1，不能把用户 Origin 的全局设置留在 0
        self.assertEqual(p.app.phkar, 1)

    def test_low_ltvar_does_not_block_unlock(self):
        # LTVar 读 @PHKAR 抛异常时，仍必须关锁成功（旧代码在此失效）
        p = self._plotter(phkar_locked=True, ltvar_raises=True)
        geom = p.set_page(89.0, 60.0)
        self.assertAlmostEqual(geom["readback"]["width_mm"], 89.0, delta=0.2)


class TestSessionGuard(unittest.TestCase):
    """会话保护判据：区分「新实例 / 后台残留 / 用户活动实例」。

    真实场景里最坑的是后台残留的 `-Embedding` 孤儿进程：它没有窗口、没人操作，
    却会让 Dispatch 附加到它。若一律拒绝，skill 就被一个用户看不见、也无从
    关闭的进程永久堵死；若一律放行，又可能清掉用户正在编辑的工程。
    """

    def _verdict(self, before, after, visible=None, reuse=False):
        import origin_plot
        return origin_plot.classify_session(before, after, visible, reuse=reuse)[0]

    def test_no_process_yields_new(self):
        # 连接前干净，Dispatch 后出现新 PID -> 全新实例
        self.assertEqual(self._verdict([], ["111"]), "new")

    def test_orphan_present_new_instance_still_new(self):
        # 有孤儿进程，但 Dispatch 另起了新 PID -> 仍是全新实例，不该拦
        self.assertEqual(self._verdict(["22560"], ["22560", "111"]), "new")

    def test_attached_background_leftover_is_adopted(self):
        # 附加到无可见窗口的残留实例 -> 接管（否则 skill 完全不可用）
        self.assertEqual(self._verdict(["22560"], ["22560"], []), "adopt")

    def test_attached_visible_session_is_busy(self):
        # 附加到用户正开着窗口的实例 -> 必须拒绝，保护未保存工程
        self.assertEqual(self._verdict(["22560"], ["22560"], ["22560"]), "busy")

    def test_visible_session_can_be_forced(self):
        # reuse=True 时用户显式承担丢失风险
        self.assertEqual(
            self._verdict(["22560"], ["22560"], ["22560"], reuse=True), "new")

    def test_adopted_instance_is_owned_by_us(self):
        # 接管来的实例也要由本次任务负责关闭，不能泄漏
        import origin_plot
        verdict, detail = origin_plot.classify_session(
            ["22560"], ["22560"], [])
        self.assertEqual(verdict, "adopt")
        self.assertEqual(detail["pid"], "22560")

    def test_busy_reports_visible_pid(self):
        import origin_plot
        verdict, detail = origin_plot.classify_session(
            ["22560", "1"], ["22560", "1"], ["22560"])
        self.assertEqual(verdict, "busy")
        self.assertIn("22560", detail["visible_pids"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
