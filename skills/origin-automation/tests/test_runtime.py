# -*- coding: utf-8 -*-
"""需要本机 Origin 的回归测试。Origin 已在运行时整组跳过，避免清空用户工程。

运行：
    python -m unittest tests.test_runtime -v
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))

import origin_config as cfg
from origin_plot import OriginPlotter, PLOT_BOX, PLOT_BAR_H


def _origin_free():
    try:
        return not cfg.running_origin_pids()
    except Exception:
        return False


@unittest.skipUnless(_origin_free(), "Origin 已在运行，跳过以免清空用户工程")
class TestRuntime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = OriginPlotter(visible=False)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.p.quit(force=True)
        except Exception:
            pass

    def test_missing_keeps_alignment(self):
        p = self.p
        p.new_project()
        book = p.new_workbook("B_missing")
        p.write_table(["X", "Y"], [[1, 10], [2, None], [3, 30], [4, 40]],
                      book=book)
        p.set_col_types(["X", "Y"], book=book)
        p.plot_multi([2], kind=202, book=book, expect=1)
        p.activate(book)
        p.run("a1=col(1)[1]; a2=col(1)[3]; a3=col(2)[3]; a4=col(1)[4]; a5=col(2)[4];"
              "b2=col(2)[2];")
        self.assertEqual((p.var("a1"), p.var("a2")), (1.0, 3.0))
        self.assertEqual((p.var("a3"), p.var("a5")), (30.0, 40.0))
        self.assertEqual(p.var("a4"), 4.0)
        self.assertNotEqual(p.var("b2"), 30.0)

    def test_workbook_short_name(self):
        p = self.p
        p.new_project()
        short = p.new_workbook("B_long")
        self.assertNotEqual(short, "B_long")
        p.write_table(["X", "Y"], [[1, 2], [2, 3]], book=short)
        p.activate(short)
        p.run("q1=col(1)[1];")
        self.assertEqual(p.var("q1"), 1.0)

    def test_box_legend_removed(self):
        p = self.p
        p.new_project()
        book = p.new_workbook("B_box")
        p.write_table(["X", "A", "B"],
                      [[i, i * 1.0 + 1, i * 1.5 + 2] for i in range(1, 9)],
                      book=book)
        p.set_col_types(["X", "Y", "Y"], book=book)
        p.plot_multi([2, 3], kind=PLOT_BOX, book=book, expect=2)
        p.set_text_sizes(7, 7, 7, legend=False)
        gl = p.app.FindGraphLayer("")
        objs = gl.GraphObjects
        legends = [i for i in range(objs.Count) if objs(i).Name == "Legend"]
        self.assertEqual(legends, [])

    def test_bar_titles_horizontal(self):
        p = self.p
        p.new_project()
        book = p.new_workbook("B_bar")
        p.write_table(["X", "A", "B"],
                      [[i, i * 1.0 + 1, i * 1.5 + 2] for i in range(1, 9)],
                      book=book)
        p.set_col_types(["X", "Y", "Y"], book=book)
        p.plot_multi([2, 3], kind=PLOT_BAR_H, book=book, expect=2)
        p.set_axis_titles(x="Time (min)", y="Response (a.u.)")
        p.set_axis_rotation(0, 0)
        self.assertAlmostEqual(p.var("xb.rotate"), 0.0, places=1)
        self.assertAlmostEqual(p.var("yl.rotate"), 0.0, places=1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
