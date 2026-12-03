"""计算引擎与数据的最小验证（不依赖游戏、不依赖界面）。"""
from __future__ import annotations

import unittest

import numpy as np

from advisor import data as D
from advisor import engine as E
from advisor import prior as P
from advisor import synergy


def enemy(name: str, items: list[str], augments: list[str] | None = None) -> E.Enemy:
    return E.Enemy(champ=D.find_champion(name), level=13,
                   items=[D.find_item(i) for i in items], augments=augments or [])


class TestData(unittest.TestCase):
    def test_counts(self):
        self.assertGreater(len(D.champions()), 150)
        self.assertGreater(len(D.items()), 150)
        self.assertEqual(len(D.augments()), 244)

    def test_pool_is_current(self):
        pool = D.legendary_items()
        names = {i.name for i in pool}
        self.assertGreater(len(pool), 80)
        self.assertNotIn("沃格勒特的巫师帽", names)
        self.assertNotIn("金铲铲", names)
        self.assertIn("无尽之刃", names)

    def test_lookup(self):
        self.assertEqual(D.find_champion("亚索").key, "Yasuo")
        self.assertEqual(D.find_champion("疾风剑豪").key, "Yasuo")
        self.assertEqual(D.find_item("无尽之刃").id, 3031)
        self.assertIsNotNone(D.find_augment("珠光护手"))
        self.assertTrue(D.search_augments("法术强度"))


class TestTotals(unittest.TestCase):
    def setUp(self):
        self.me = D.find_champion("亚索")

    def test_level_growth(self):
        low = E.totals(self.me, 1, [])
        high = E.totals(self.me, 18, [])
        self.assertGreater(high.hp, low.hp)
        self.assertGreater(high.ad, low.ad)
        self.assertGreater(high.armor, low.armor)

    def test_item_stats_apply(self):
        base = E.totals(self.me, 13, [])
        ie = E.totals(self.me, 13, [D.find_item("无尽之刃")])
        self.assertAlmostEqual(ie.crit - base.crit, 0.25, places=3)
        self.assertGreaterEqual(ie.ad, base.ad + 70)

    def test_augment_weights_change_valuation(self):
        it = D.find_item("灭世者的死亡之帽")
        raw = E.totals(self.me, 13, [it], {})
        boosted = E.totals(self.me, 13, [it], synergy.my_weights(["尤里卡"]))
        self.assertGreater(boosted.ap, raw.ap)


class TestDamage(unittest.TestCase):
    def test_penetration_helps_against_armor(self):
        me = D.find_champion("凯特琳")
        mine = E.totals(me, 13, [D.find_item("无尽之刃")])
        tanky = enemy("德玛西亚之力", ["日炎斗篷", "荆棘之甲"])
        no_pen = E.damage_profile(mine, me, 13, tanky.totals())["total"]
        pen_item = D.find_item("多米尼克领主的致意")
        mine_pen = E.totals(me, 13, [D.find_item("无尽之刃"), pen_item])
        with_pen = E.damage_profile(mine_pen, me, 13, tanky.totals())["total"]
        self.assertGreater(with_pen, no_pen)

    def test_more_hp_more_ehp(self):
        me = D.find_champion("亚索")
        t1 = E.totals(me, 13, [])
        t2 = E.totals(me, 13, [D.find_item("狂徒铠甲")])
        self.assertGreater(E.effective_hp(t2, 0.7, 0.3), E.effective_hp(t1, 0.7, 0.3))


class TestRecommend(unittest.TestCase):
    def setUp(self):
        self.me = D.find_champion("亚索")
        self.items = [D.find_item(n) for n in ("无尽之刃", "破败王者之刃")]

    def test_sorted_and_bounded(self):
        mine = E.totals(self.me, 13, self.items)
        sugg = E.recommend(mine, self.me, 13, [enemy("光辉女郎", ["卢登的回声"])], self.items)
        self.assertTrue(sugg)
        scores = [s.score for s in sugg]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertTrue(all(s.item.id not in {i.id for i in self.items} for s in sugg))

    def test_never_suggests_owned(self):
        mine = E.totals(self.me, 13, self.items)
        sugg = E.recommend(mine, self.me, 13, [enemy("光辉女郎", [])], self.items)
        self.assertFalse({s.item.id for s in sugg} & {i.id for i in self.items})

    def test_grievous_when_healing_heavy(self):
        mine = E.totals(self.me, 13, self.items)
        healers = [enemy("祖安狂人", ["振奋盔甲", "贪欲九头蛇"]),
                   enemy("河流之王", ["振奋盔甲", "心之钢"])]
        sugg = E.recommend(mine, self.me, 13, healers, self.items, top_n=40)
        names = [s.item.name for s in sugg]
        self.assertTrue(any("重伤" in (s.item.desc or "") for s in sugg) or "荆棘之甲" in names,
                        "面对高续航阵容应能给出重伤类装备")

    def test_prior_blend_present(self):
        prior = P.load()
        mine = E.totals(self.me, 13, self.items)
        sugg = E.recommend(mine, self.me, 13, [enemy("光辉女郎", ["卢登的回声"])],
                           self.items, my_augments=["暴击律动"], prior=prior, top_n=20)
        self.assertTrue(any(s.stat_n > 0 for s in sugg), "统计先验应该能匹配到样本")


class TestDeathDetector(unittest.TestCase):
    def _color(self, sat=200, n=64):
        img = np.zeros((n, n, 3), dtype=np.uint8)
        img[..., 0] = 200
        img[..., 1] = 40
        img[..., 2] = 40
        return img

    def _gray(self, n=64):
        img = np.full((n, n, 3), 120, dtype=np.uint8)
        return img

    def test_death_then_respawn(self):
        from advisor.vision.death import DeathConfig, DeathDetector
        det = DeathDetector(DeathConfig(confirm_frames=2, alive_frames=2, min_dead_seconds=0.1))
        color = self._color()
        det.calibrate([color] * 5)
        self.assertGreater(det.st.baseline, 10)
        t = 0.0
        events = []
        for _ in range(3):
            events.append(det.update(self._gray(), t))
            t += 0.1
        self.assertIn("death", events)
        for _ in range(3):
            events.append(det.update(color, t))
            t += 0.1
        self.assertIn("respawn", events)

    def test_short_gray_is_ignored(self):
        from advisor.vision.death import DeathConfig, DeathDetector
        det = DeathDetector(DeathConfig(confirm_frames=5, alive_frames=3, min_dead_seconds=2.0))
        color = self._color()
        det.calibrate([color] * 5)
        self.assertIsNone(det.update(self._gray(), 0.0))
        self.assertEqual(det.st.state, "suspect")
        self.assertIsNone(det.update(color, 0.2))
        self.assertEqual(det.st.state, "alive")


class TestStatEfficiency(unittest.TestCase):
    def test_ap_item_penalised_on_ad_champ(self):
        y = D.find_champion("亚索")
        hat = D.find_item("灭世者的死亡之帽")
        self.assertLess(E.stat_efficiency(y, hat), 0.5)
        enemies = [enemy("德玛西亚之力", [])]
        mine = E.totals(y, 13, [])
        sugg = E.recommend(mine, y, 13, enemies, [], top_n=30)
        self.assertNotIn("灭世者的死亡之帽", [s.item.name for s in sugg[:5]])


class TestWinRate(unittest.TestCase):
    def test_even_teams_near_50(self):
        from advisor import winrate as W
        y = D.find_champion("亚索")
        same = W.PlayerView(y, 13, [], [])
        self.assertAlmostEqual(W.team_win_prob([same], [same]).prob, 0.5, places=3)
        mirror = W.PlayerView(y, 13, [D.find_item("无尽之刃")], [])
        wp = W.team_win_prob([mirror], [same])
        self.assertGreater(wp.prob, 0.5)
        self.assertLess(wp.prob, 0.95)

    def test_stronger_team_higher(self):
        from advisor import winrate as W
        y = D.find_champion("亚索")
        g = D.find_champion("德玛西亚之力")
        strong = W.PlayerView(y, 18, [D.find_item("无尽之刃"), D.find_item("破败王者之刃"),
                                      D.find_item("三相之力")], ["珠光护手"])
        weak = W.PlayerView(g, 8, [], [])
        wp = W.team_win_prob([strong], [weak])
        self.assertGreater(wp.prob, 0.6)
        self.assertGreater(wp.ratio, 1.0)

    def test_kda_moves_power(self):
        from advisor import winrate as W
        y = D.find_champion("亚索")
        good = W.PlayerView(y, 13, [], [], kda=(10, 1, 8))
        bad = W.PlayerView(y, 13, [], [], kda=(0, 8, 1))
        ref = [D.find_champion("德玛西亚之力")]
        self.assertGreater(W.player_power(good, [enemy("德玛西亚之力", [])])["power"],
                           W.player_power(bad, [enemy("德玛西亚之力", [])])["power"])

    def test_six_items_detection(self):
        from advisor import winrate as W
        y = D.find_champion("亚索")
        full = W.PlayerView(y, 18, [D.find_item(n) for n in
                                    ("无尽之刃", "破败王者之刃", "三相之力", "狂徒铠甲", "死亡之舞", "振奋盔甲")])
        self.assertEqual(W.six_item_enemies([full]), [y.short])

    def test_tab_prompt_stops_after_augments_done(self):
        from advisor import winrate as W
        self.assertTrue(W.should_prompt_tab([12, 13]))
        self.assertFalse(W.should_prompt_tab([15, 16]))
        self.assertFalse(W.should_prompt_tab([18, 18]))
        self.assertFalse(W.should_prompt_tab([18, 18], threshold=18))


class TestTargetPanel(unittest.TestCase):
    def test_parse_champion_panel(self):
        from advisor.vision import target_panel as TP
        lines = ["影流之主", "生命值 2650/2650", "攻击力 245", "法术强度 80",
                 "护甲 96", "魔法抗性 65", "攻击速度 1.12", "技能急速 45", "移动速度 420"]
        p = TP.parse(lines)
        self.assertEqual(p.kind, "champion")
        self.assertTrue(p.ok)
        self.assertEqual(p.stats["ad"], 245)
        self.assertEqual(p.stats["armor"], 96)
        self.assertEqual(p.stats["ms"], 420)
        self.assertTrue(TP.is_my_enemy(p, ["影流之主"]))

    def test_reject_structures_and_minions(self):
        from advisor.vision import target_panel as TP
        tower = TP.parse(["防御塔", "生命值 3600"])
        minion = TP.parse(["近战小兵", "攻击力 58"])
        summon = TP.parse(["守卫", "生命值 3"])
        self.assertEqual(tower.kind, "structure")
        self.assertEqual(minion.kind, "minion")
        self.assertEqual(summon.kind, "summon")
        self.assertFalse(TP.is_my_enemy(tower, ["防御塔"]))
        self.assertFalse(tower.ok)


class TestScreenClassifier(unittest.TestCase):
    """用真实录像抽的帧（tests/fixtures）验证版式分类。"""

    EXPECT = {20: "cards", 40: "game", 252: "cards", 300: "game",
              344: "dead", 499: "dead", 647: "game", 780: "game"}

    SCOREBOARD = ["frame_sb78", "frame_sb111", "frame_sb285", "frame_sb1060"]
    EXTRA = {"frame_cards504": "cards", "frame_game1200": "game"}

    def test_fixtures(self):
        import pathlib
        import numpy as np
        from PIL import Image
        from advisor.vision import screens
        base = pathlib.Path(__file__).parent / "fixtures"
        for t, want in self.EXPECT.items():
            img = np.asarray(Image.open(base / f"frame_{t}.jpg").convert("RGB"))
            got = screens.classify(img).kind
            self.assertEqual(got, want, f"frame {t}: 期望 {want} 实际 {got}")

    def test_scoreboard_and_extra(self):
        import pathlib
        import numpy as np
        from PIL import Image
        from advisor.vision import screens
        base = pathlib.Path(__file__).parent / "fixtures"
        for name in self.SCOREBOARD:
            img = np.asarray(Image.open(base / f"{name}.jpg").convert("RGB"))
            self.assertEqual(screens.classify(img).kind, "scoreboard", name)
        for name, want in self.EXTRA.items():
            img = np.asarray(Image.open(base / f"{name}.jpg").convert("RGB"))
            self.assertEqual(screens.classify(img).kind, want, name)


class TestTracker(unittest.TestCase):
    def test_hold_bridges_short_gaps(self):
        from advisor.vision import screens
        tr = screens.Tracker(hold=0.8)
        s = screens.ScreenState
        seq = [s("game", 0.7, {}), s("cards", 0.9, {}), s("game", 0.7, {}), s("game", 0.7, {})]
        out = [tr.update(st, t) for st, t in zip(seq, [0.0, 0.1, 0.5, 1.5])]
        self.assertEqual(out, ["game", "cards", "cards", "game"])


class TestRespawn(unittest.TestCase):
    def test_death_with_countdown(self):
        from advisor.vision import respawn
        r = respawn.parse(["返回手", "21"])
        self.assertTrue(r.dead)
        self.assertEqual(r.seconds, 21)

    def test_chinese_countdown_line(self):
        from advisor.vision import respawn
        r = respawn.parse(["重生倒计时 8秒"])
        self.assertTrue(r.dead)
        self.assertEqual(r.seconds, 8)

    def test_alive(self):
        from advisor.vision import respawn
        self.assertFalse(respawn.parse(["攻击力 205", "护甲 96"]).dead)


class TestHorses(unittest.TestCase):
    def _p(self, name, champ, items=(), kda=(0, 0, 0), ally=True, me=False):
        return __import__("advisor.horses", fromlist=["x"]).HorsePlayer(
            name, champ, 16, list(items), [], kda, ally, me)

    def test_tiers_and_target(self):
        from advisor import horses as H
        y = D.find_champion("亚索")
        g = D.find_champion("德玛西亚之力")
        lx = D.find_champion("光辉女郎")
        strong = self._p("盖伦", g, [D.find_item("日炎斗篷")], (8, 1, 9))
        weak = self._p("拉克丝", lx, [], (0, 6, 2))
        enemy = self._p("卡莎", D.find_champion("虚空之女"), [D.find_item("无尽之刃")], (12, 2, 5), ally=False)
        me = self._p("我", y, [D.find_item("无尽之刃")], (5, 4, 6), me=True)
        rs = H.rate([me, strong, weak, enemy])
        tiers = {r.name: r.tier for r in rs}
        self.assertEqual(tiers["我"], "—")
        # 分档在「除我以外」的已登记玩家之间排，所以最强的敌人也能占上等马
        self.assertEqual(tiers["卡莎"], "上等马")
        self.assertEqual(tiers["盖伦"], "中等马")
        self.assertEqual(tiers["拉克丝"], "下等马")
        self.assertEqual(H.best_target(rs).name, "卡莎")

    def test_summary_text(self):
        from advisor import horses as H
        rs = H.rate([self._p("盖伦", D.find_champion("德玛西亚之力"), [], (1, 1, 1))])
        self.assertIn("队友评级", H.summary(rs))


class TestOfficial(unittest.TestCase):
    def test_snapshot(self):
        from advisor import official as O
        self.assertTrue(O.available())
        self.assertTrue(O.core_build(157))
        sk = O.top_skill_order(157)
        self.assertIn("max", sk)

    def test_band_switch(self):
        from advisor import stats_view as S
        S.set_band("前5%")
        self.assertEqual(S.current_band(), "high")
        self.assertGreater(len(S.heroes()), 100)
        S.set_band("全体")
        self.assertIsNone(S.current_band())


class TestAudit(unittest.TestCase):
    def test_no_forbidden_apis(self):
        from advisor import audit
        res = audit.scan()
        self.assertEqual(res["forbidden"], [], audit.format_report(res))


class TestAuth(unittest.TestCase):
    def test_password(self):
        from advisor import auth
        self.assertTrue(auth.verify("1156500645"))
        self.assertFalse(auth.verify("0000"))
        self.assertFalse(auth.verify(""))

    def test_hash_not_plaintext(self):
        from advisor import auth
        raw = open(auth.__file__, encoding="utf-8").read()
        self.assertNotIn("1156500645", raw)


class TestLLM(unittest.TestCase):
    def test_toggle_persists(self):
        import tempfile, pathlib
        from advisor import llm
        old = llm.CONFIG
        llm.CONFIG = pathlib.Path(tempfile.mkdtemp()) / "config.json"
        try:
            llm.set_enabled(True)
            self.assertTrue(llm.CONFIG.read_text(encoding="utf-8").find('"enabled": true') >= 0)
            llm.set_enabled(False)
            self.assertIn('"enabled": false', llm.CONFIG.read_text(encoding="utf-8"))
        finally:
            llm.CONFIG = old

    def test_effect_json_parsing(self):
        import json
        from advisor import llm
        old = llm.chat
        try:
            llm.chat = lambda *a, **k: '```json\n{"trigger":"passive","damage_type":"none",' \
                                      '"flat":0,"ratios":{"ad":0,"bonus_ad":0,"ap":0,"max_hp":0,' \
                                      '"missing_hp":0,"armor":0,"mr":0},"cooldown":0,' \
                                      '"conditions":[],"tags":["shield"]}\n```'
            eff = llm.extract_effect("items", "测试", "给个护盾")
            self.assertEqual(eff["tags"], ["shield"])
        finally:
            llm.chat = old

    def test_available_needs_key(self):
        import os
        from advisor import llm
        old_env = os.environ.pop("DEEPSEEK_API_KEY", None)
        import advisor.llm as _l
        old_bundled = _l._bundled_key
        _l._bundled_key = lambda: ""
        try:
            self.assertFalse(llm.available())
        finally:
            _l._bundled_key = old_bundled
            if old_env:
                os.environ["DEEPSEEK_API_KEY"] = old_env


class TestOcrPipeline(unittest.TestCase):
    def test_cards_with_fake_reader(self):
        import numpy as np
        from advisor.vision import ocr
        old = ocr.read
        try:
            ocr.read = lambda img: [{"text": "珠光护手", "score": 0.9, "box": [(0, 0)]},
                                    {"text": "回归基本功", "score": 0.9, "box": [(0, 0)]},
                                    {"text": "暴击律动", "score": 0.9, "box": [(0, 0)]}]
            names = ocr.read_cards(np.zeros((360, 640, 3), dtype=np.uint8))
            self.assertTrue(names)
        finally:
            ocr.read = old

    def test_loading_pipeline_fake(self):
        import numpy as np
        from advisor.vision import pipeline
        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        blocks = []
        names = ["疾风剑豪", "德玛西亚之力", "光辉女郎", "虚空之女", "殇之木乃伊",
                 "影流之主", "卡牌大师", "祖安狂人", "河流之王", "探险家"]
        for i, n in enumerate(names):
            y = 50 if i < 5 else 200
            x = 50 + (i % 5) * 100
            blocks.append({"text": n, "box": [(x, y), (x + 40, y), (x + 40, y + 30), (x, y + 30)]})
        res = pipeline.scan_loading(frame, reader=lambda f: blocks)
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["allies"]), 5)


class TestLayout(unittest.TestCase):
    def test_scaling_across_resolutions(self):
        from advisor.vision import layout as L
        base = L.CHAMP_SELECT.px("team_icon", 1920, 1080)[0]
        for w, h, k in ((2560, 1440, 4 / 3), (3840, 2160, 2.0)):
            box = L.CHAMP_SELECT.px("team_icon", w, h)[0]
            self.assertAlmostEqual(box[0] / base[0], k, places=2)
            self.assertAlmostEqual(box[2] / base[2], k, places=2)

    def test_ui_factor_and_margin(self):
        from advisor.vision import layout as L
        self.assertAlmostEqual(L.ui_factor(1080), 1.0, places=2)
        self.assertAlmostEqual(L.ui_factor(2160), 2.0, places=2)
        self.assertEqual(L.margin(1080), 118)
        self.assertGreater(L.margin(2160), 200)


class TestChampSelect(unittest.TestCase):
    def test_read_and_split(self):
        from advisor.vision import champselect as C
        names = C.read_names(["疾风剑豪", "德玛西亚之力", "光辉女郎", "虚空之女",
                              "殇之木乃伊", "影流之主", "卡牌大师", "祖安狂人", "河流之王", "探险家"])
        self.assertEqual(names[0], "亚索")
        allies, enemies = C.split_teams(names)
        self.assertEqual(len(allies), 5)
        self.assertEqual(len(enemies), 5)

    def test_fuzzy(self):
        from advisor.vision import champselect as C
        self.assertEqual(C.read_names(["亚索"])[0], "亚索")
        self.assertTrue(C.read_names(["德玛西亚之"]))  # 少一个字也能匹配


class TestReviewAnalyze(unittest.TestCase):
    def _events(self, wins, allies, enemies=()):
        evs = [{"t": 0.0, "kind": "state", "data": {"hash": "h", "state": {
            "champ": "亚索", "level": 16, "allies": allies, "enemies": list(enemies)}}}]
        for i, w in enumerate(wins):
            evs.append({"t": 60.0 * (i + 1), "kind": "live", "data": {"win": w, "top": []}})
        return evs

    def test_conclusion(self):
        from advisor import review as R
        evs = self._events([0.55, 0.4, 0.3], [{"champ": "德玛西亚之力", "kda": "8/1/9"},
                                              {"champ": "光辉女郎", "kda": "0/8/1"}])
        a = R.analyze(evs)
        self.assertEqual(a["result"], "负")
        self.assertTrue(a["turning"])
        self.assertIsNotNone(a["sinner"])
        self.assertEqual(a["scapegoat"]["name"], a["sinner"]["name"])

    def test_chart_file(self):
        import tempfile, pathlib
        from advisor import review as R
        evs = self._events([0.5, 0.6], [])
        out = pathlib.Path(tempfile.mkdtemp()) / "c.png"
        self.assertTrue(R.chart(evs, out))
        self.assertTrue(out.exists())


class TestTimeline(unittest.TestCase):
    def test_roundtrip_and_review(self):
        import pathlib, tempfile, time
        from advisor import timeline as T, review as R
        root = pathlib.Path(tempfile.mkdtemp())
        s = T.Session(root)
        s.log("death")
        s.snapshot({"champ": "亚索", "level": 13, "items": [], "augments": [], "enemies": []}, "t")
        s.log("live", state_hash="x", win=0.5, top=[(1, "A", 0.5)], ms=10)
        s.close()
        evs = T.load(s.path)
        self.assertEqual(len(evs), 3)
        md = R.build(evs)
        self.assertIn("本局复盘", md)
        self.assertIn("事件", md)

    def test_drift_detects_change(self):
        from advisor import timeline as T
        evs = [{"t": 1, "kind": "state", "data": {"hash": "h", "state": {"x": 1}}},
               {"t": 2, "kind": "live", "data": {"state_hash": "h", "top": [(1, "A", 0.5)]}}]
        class S:
            def __init__(self, i):
                self.item = type("I", (), {"id": i, "name": "x"})
                self.score = 0.4
        class R:
            suggestions = [S(2)]
        found = T.drift_check(evs, lambda st: R())
        self.assertTrue(found and "顺序" in found[0]["issue"])


class TestLive(unittest.TestCase):
    def test_compute_snapshot(self):
        from advisor.live import Snapshot, compute_snapshot
        snap = Snapshot("亚索", 13, ("无尽之刃",), (), (("德玛西亚之力", (), ()),), ())
        res = compute_snapshot(snap)
        self.assertFalse(res.error)
        self.assertTrue(res.suggestions)
        self.assertGreater(res.elapsed_ms, 0)

    def test_snapshot_key_changes(self):
        from advisor.live import Snapshot
        a = Snapshot("亚索", 13, ("无尽之刃",), (), ())
        b = Snapshot("亚索", 14, ("无尽之刃",), (), ())
        self.assertNotEqual(a.key(), b.key())


class TestRoute(unittest.TestCase):
    def test_first_pick_only_offered(self):
        from advisor import route as R
        y = D.find_champion("亚索")
        rows = R.rank_augments(y, [], offer=["珠光护手", "暴击律动", "回归基本功"])
        self.assertEqual(len(rows), 3)
        self.assertEqual({r.name_zh for r in rows}, {"珠光护手", "暴击律动", "回归基本功"})

    def test_route_has_plan_and_build(self):
        from advisor import route as R
        y = D.find_champion("亚索")
        r = R.plan_route(y, 1)
        self.assertTrue(r.first)
        self.assertTrue(r.build)
        self.assertEqual(len({s.item.id for s in r.build}), len(r.build))
        self.assertIn("棱彩", r.by_tier)

    def test_build_skips_owned(self):
        from advisor import route as R
        y = D.find_champion("亚索")
        ie = D.find_item("无尽之刃")
        r = R.plan_route(y, 13, owned_items=[ie])
        self.assertNotIn(ie.id, [s.item.id for s in r.build])

    def test_augment_winrate_uses_hero_data(self):
        from advisor import route as R
        y = D.find_champion("亚索")
        rows = R.rank_augments(y, [], top_n=20)
        self.assertTrue(any(r.games > 1000 for r in rows))
        self.assertEqual(rows, sorted(rows, key=lambda r: -r.score))


if __name__ == "__main__":
    unittest.main()
