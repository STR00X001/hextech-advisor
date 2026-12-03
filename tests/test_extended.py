"""扩展测试：打包路径、配置、数据完整性、端到端流程。"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import unittest

from advisor import data as D


class TestPaths(unittest.TestCase):
    def test_dev_paths(self):
        from advisor import paths
        self.assertFalse(paths.frozen())
        self.assertTrue(paths.data_dir().joinpath("items.json").exists())

    def test_frozen_paths(self):
        from advisor import paths
        tmp = pathlib.Path(tempfile.mkdtemp())
        (tmp / "data").mkdir()
        old_frozen, old_meipass = getattr(sys, "frozen", None), getattr(sys, "_MEIPASS", None)
        try:
            sys.frozen = True
            sys._MEIPASS = str(tmp)
            self.assertTrue(paths.frozen())
            self.assertEqual(paths.data_dir(), tmp / "data")
        finally:
            if old_frozen is None:
                del sys.frozen
            else:
                sys.frozen = old_frozen
            if old_meipass is None:
                del sys._MEIPASS
            else:
                sys._MEIPASS = old_meipass

    def test_user_dir_appdata(self):
        from advisor import paths
        old = os.environ.get("APPDATA")
        os.environ["APPDATA"] = tempfile.mkdtemp()
        try:
            self.assertTrue(str(paths.user_dir()).endswith("HextechAdvisor"))
        finally:
            if old is None:
                del os.environ["APPDATA"]
            else:
                os.environ["APPDATA"] = old


class TestConfig(unittest.TestCase):
    def setUp(self):
        from advisor import llm
        self.llm = llm
        self.old = llm.CONFIG
        llm.CONFIG = pathlib.Path(tempfile.mkdtemp()) / "config.json"

    def tearDown(self):
        self.llm.CONFIG = self.old

    def test_key_from_config(self):
        self.llm.set_api_key("sk-test-123")
        os.environ.pop("DEEPSEEK_API_KEY", None)
        self.assertEqual(self.llm.api_key(), "sk-test-123")
        self.assertTrue(self.llm.available())

    def test_enabled_requires_key(self):
        self.llm.set_api_key("")
        self.llm.set_enabled(True)
        os.environ.pop("DEEPSEEK_API_KEY", None)
        self._old_default = getattr(self.llm, "DEFAULT_KEY", "")
        self.llm.DEFAULT_KEY = ""
        self.assertFalse(self.llm.enabled())
        self.llm.set_api_key("sk-x")
        self.assertTrue(self.llm.enabled())
        self.llm.DEFAULT_KEY = self._old_default


class TestDataIntegrity(unittest.TestCase):
    def test_items(self):
        items = D.items()
        self.assertGreater(len(items), 150)
        names = [i.name for i in items]
        self.assertEqual(len(names), len(set(names)), "装备名应去重")
        self.assertTrue(all(i.cost > 0 for i in items))
        ah = [i for i in items if i.ah > 0]
        self.assertGreater(len(ah), 50, "技能急速覆盖应 > 50 件")

    def test_trinity_ah(self):
        it = D.find_item("三相之力")
        self.assertEqual(it.ah, 15.0)  # 标准三相 AH=15

    def test_champions_and_kits(self):
        champs = D.champions()
        self.assertGreater(len(champs), 150)
        kits = D.kits()
        covered = sum(1 for c in champs if c.key in kits)
        self.assertGreater(covered / len(champs), 0.9)

    def test_augments(self):
        augs = D.augments()
        self.assertEqual(len(augs), 244)
        self.assertTrue(all(a.get("name_zh") or a.get("name_en") for a in augs))


class TestEngineStability(unittest.TestCase):
    def test_deterministic(self):
        from advisor import engine as E, prior as P
        me = D.find_champion("亚索")
        items = [D.find_item("无尽之刃"), D.find_item("破败王者之刃")]
        enemies = [E.Enemy(D.find_champion("德玛西亚之力"), 13, [D.find_item("日炎斗篷")], [])]
        mine = E.totals(me, 13, items)
        a = E.recommend(mine, me, 13, enemies, items, prior=P.load(), top_n=5)
        b = E.recommend(mine, me, 13, enemies, items, prior=P.load(), top_n=5)
        self.assertEqual([s.item.id for s in a], [s.item.id for s in b])
        self.assertEqual([round(s.score, 6) for s in a], [round(s.score, 6) for s in b])


class TestWinRateModel(unittest.TestCase):
    def test_mirror_is_even(self):
        from advisor import winrate as W
        y = D.find_champion("亚索")
        v = W.PlayerView(y, 13, [], [])
        self.assertAlmostEqual(W.team_win_prob([v], [v]).prob, 0.5, places=3)

    def test_bad_kda_lowers(self):
        from advisor import winrate as W
        self.assertLess(W._kda_mult((0, 8, 1)), 1.0)
        self.assertGreater(W._kda_mult((10, 1, 8)), 1.0)


class TestReviewEdges(unittest.TestCase):
    def test_no_curve(self):
        from advisor import review as R
        a = R.analyze([{"t": 0, "kind": "death", "data": {}}])
        self.assertEqual(a["result"], "未知")
        self.assertFalse(a["turning"])

    def test_win_side_no_scapegoat(self):
        from advisor import review as R
        evs = [{"t": 0, "kind": "live", "data": {"win": 0.6, "top": []}},
               {"t": 60, "kind": "live", "data": {"win": 0.7, "top": []}}]
        a = R.analyze(evs)
        self.assertEqual(a["result"], "胜")
        self.assertIsNone(a["scapegoat"])

    def test_chart_needs_two_points(self):
        from advisor import review as R
        p = pathlib.Path(tempfile.mkdtemp()) / "x.png"
        self.assertIsNone(R.chart([{"t": 0, "kind": "live", "data": {"win": 0.5}}], p))


class TestTimelineEdges(unittest.TestCase):
    def test_missing_snapshot(self):
        from advisor import timeline as T
        evs = [{"t": 0, "kind": "live", "data": {"state_hash": "nope", "top": [(1, "A", 0.5)]}}]
        found = T.drift_check(evs, lambda st: None)
        self.assertTrue(found and "找不到" in found[0]["issue"])

    def test_hash_stable(self):
        from advisor import timeline as T
        a = T._hash({"x": 1, "y": [1, 2]})
        b = T._hash({"y": [1, 2], "x": 1})
        self.assertEqual(a, b)


class TestLoadingAndChampSelect(unittest.TestCase):
    def test_loading_two_layouts(self):
        from advisor.vision import loading as L
        boxes = []
        for i, n in enumerate(["疾风剑豪", "德玛西亚之力", "光辉女郎", "虚空之女", "殇之木乃伊"]):
            boxes.append({"text": n, "box": [(100 + i * 200, 100), (180 + i * 200, 100),
                                             (180 + i * 200, 160), (100 + i * 200, 160)]})
        for i, n in enumerate(["影流之主", "卡牌大师", "祖安狂人", "河流之王", "探险家"]):
            boxes.append({"text": n, "box": [(100 + i * 200, 400), (180 + i * 200, 400),
                                             (180 + i * 200, 460), (100 + i * 200, 460)]})
        r = L.read(None, reader=lambda f: boxes)
        self.assertEqual(len(r.allies), 5)
        self.assertEqual(r.axis, "y")

    def test_loading_not_enough(self):
        from advisor.vision import loading as L
        self.assertFalse(L.parse_texts(["亚索", "盖伦"]).ok)


class TestPackaging(unittest.TestCase):
    def test_spec_and_workflow(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        spec = (root / "packaging" / "advisor.spec").read_text(encoding="utf-8")
        self.assertIn("data", spec)
        self.assertTrue((root / ".github" / "workflows" / "build-windows.yml").exists())
        self.assertTrue((root / "packaging" / "build_windows.ps1").exists())


if __name__ == "__main__":
    unittest.main()
