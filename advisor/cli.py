"""命令行入口：demo 场景 / 交互式登记 / 自检。

GUI 之外的这些命令用来核对计算过程，也方便在没有游戏窗口的机器上验证。
"""
from __future__ import annotations

import argparse

from . import data as D
from . import engine as E
from . import prior as P
from . import route as R
from . import synergy


def build_enemy(name: str, level: int, items: list[str], augments: list[str]) -> E.Enemy:
    champ = D.find_champion(name)
    if not champ:
        raise SystemExit(f"找不到英雄：{name}")
    its = []
    for n in items:
        it = D.find_item(n)
        if not it:
            raise SystemExit(f"找不到装备：{n}")
        its.append(it)
    return E.Enemy(champ=champ, level=level, items=its, augments=augments)


def demo() -> None:
    me = D.find_champion("亚索")
    my_items = [D.find_item(n) for n in ("无尽之刃", "破败王者之刃", "狂战士胫甲")]
    my_items = [i for i in my_items if i]
    my_aug = ["暴击律动", "回归基本功"]
    level = 13

    enemies = [
        build_enemy("盖伦", 13, ["日炎斗篷", "荆棘之甲"], ["坦克引擎"]),
        build_enemy("拉克丝", 13, ["卢登的回声", "灭世者的死亡之帽"], ["尤里卡"]),
        build_enemy("卡莎", 13, ["无尽之刃", "破败王者之刃"], ["珠光护手"]),
        build_enemy("阿木木", 13, ["日炎斗篷", "深渊面具"], ["歌利亚巨人"]),
        build_enemy("劫", 13, ["幽梦之灵", "收集者"], ["秘术冲拳"]),
    ]

    weights = synergy.my_weights(my_aug)
    mine = E.totals(me, level, my_items, weights)
    print("== 我方面板（含海克斯权重）")
    print(f"AD {mine.ad:.0f} | AP {mine.ap:.0f} | 攻速 {mine.atk_speed:.2f} | 暴击 {mine.crit*100:.0f}% "
          f"| 急速 {mine.ah:.0f} | HP {mine.hp:.0f} | 护甲 {mine.armor:.0f} | 魔抗 {mine.mr:.0f}")
    print("海克斯权重:", weights or "无")

    print("\n== 每个敌人的威胁与击杀时间")
    for e, prof in ((e, e.dps_vs(mine)) for e in enemies):
        t = e.totals()
        dmg = E.damage_profile(mine, me, level, t)["total"]
        ehp = E.effective_hp(t, *E._blend(prof))
        print(f"{e.champ.name:<6} HP {t.hp:5.0f} 护甲 {t.armor:4.0f} 魔抗 {t.mr:4.0f} | "
              f"对我的 DPS {prof['total']:6.0f} | 我杀他 {ehp/dmg:5.2f}s")

    print("\n== 下一件推荐")
    sugg = E.recommend(mine, me, level, enemies, my_items, my_augments=my_aug, prior=P.load())
    for i, s in enumerate(sugg, 1):
        stat = f"统计 {s.stat_delta:+.1f}%（{s.stat_n} 局）" if s.stat_n else "统计 无样本"
        print(f"{i}. {s.item.name:<12} 分数 {s.score:+.3f} | 击杀速度 {s.ttk_gain*100:+.1f}% | "
              f"等效血量 {s.ehp_gain*100:+.1f}% | 输出 {s.dps_gain*100:+.1f}% | {stat}")
        for r in s.reasons:
            print(f"     · {r}")


def route_cmd(args) -> None:
    champ = D.find_champion(args.hero)
    if not champ:
        raise SystemExit(f"找不到英雄：{args.hero}")
    enemies = [build_enemy(n, args.level, [], []) for n in (args.enemies or "").split(",") if n]
    offer = [n.strip() for n in (args.offer or "").split(",") if n.strip()]
    r = R.plan_route(champ, args.level, enemies=enemies, offer=offer or None)
    print(f"== {champ.short} Lv{args.level} 路线")
    print("\n[首抢]")
    for i, a in enumerate(r.first, 1):
        tag = "（三选一）" if offer else ""
        print(f"{i}. {a.name_zh:<10} 分数 {a.score:+.2f} | 胜率 {a.winrate*100:.1f}% "
              f"({a.games}局) | 适配 {a.fit:+.2f} | 联动 {a.pair:+.2f} {tag}")
        for why in a.reasons:
            print(f"     · {why}")
    print("\n[后续海克斯倾向]")
    for i, a in enumerate(r.next_augments, 1):
        print(f"{i}. {a.name_zh:<10} {a.tier:<4} 分数 {a.score:+.2f} | {a.winrate*100:.1f}% ({a.games}局)")
    print("\n[出装顺序]")
    total = 0
    for st in r.build:
        total += st.item.cost
        print(f"{st.slot}. {st.item.name:<12} {st.item.cost:>5}金 累计{total:>5} | "
              f"分数 {st.score:+.2f} 击杀{st.ttk_gain*100:+.0f}% 生存{st.ehp_gain*100:+.0f}%")
        print(f"     {st.reason}" + (f"（备选：{st.alt}）" if st.alt else ""))
    for n in r.notes:
        print("注：" + n)


def audit() -> None:
    from . import audit as A
    res = A.scan()
    print(A.format_report(res))
    raise SystemExit(0 if not res["forbidden"] else 1)


def doctor() -> None:
    import sys
    from . import official, stats_view
    from .vision import ocr
    print("Python", sys.version.split()[0])
    print("官方数据:", "已加载" if official.available() else "缺失（跑 tools/fetch_official.py）")
    print("统计数据: 英雄", len(stats_view.heroes()), "· 分段", stats_view.current_band() or "全体")
    info = ocr.doctor()
    print("OCR:", info)
    if not info["ready"]:
        print("  Python 3.14 没有 onnxruntime 轮子，按 README「OCR」一节建 3.12 环境再装。")


def preview() -> None:
    """把悬浮窗按示例数据弹出来看一眼（不启动截屏和热键）。"""
    import tkinter as tk
    from . import live, ui
    root = tk.Tk()
    root.withdraw()
    st = ui.AdviceState(champ="亚索", level=13,
                        items=["无尽之刃", "破败王者之刃", "", "", "", ""],
                        augments=["暴击律动", "回归基本功"])
    for i, name in enumerate(["德玛西亚之力", "光辉女郎", "虚空之女", "殇之木乃伊", "影流之主"]):
        st.enemies[i].champ = name
    st.enemies[2].items = ["无尽之刃", "破败王者之刃", "三相之力", "狂徒铠甲", "死亡之舞", "振奋盔甲"]
    overlay = ui.Overlay(root, st, on_open_panel=lambda: None, on_recompute=lambda: None)
    overlay.refresh()
    snap = live.Snapshot(st.champ, st.level, tuple(st.items), tuple(st.augments),
                         tuple((e.champ, tuple(e.items), tuple(e.augments)) for e in st.enemies), ())
    res = live.compute_snapshot(snap)
    overlay.show("已复活 · 按 Tab 看对面 → 点「登记」", ui.OK)
    overlay.render(res)
    root.mainloop()


def selftest() -> None:
    """不依赖游戏的最小自检：数据能加载、面板能算、推荐有输出。"""
    assert len(D.champions()) > 100, "英雄数据缺失"
    assert len(D.items()) > 100, "装备数据缺失"
    assert len(D.augments()) > 200, "海克斯数据缺失"
    me = D.find_champion("亚索")
    assert me is not None
    t = E.totals(me, 13, [])
    assert t.ad > 50 and t.hp > 800
    enemies = [build_enemy("盖伦", 13, ["日炎斗篷"], [])]
    s = E.recommend(t, me, 13, enemies, [])
    assert s and s[0].score >= s[-1].score
    print("selftest OK：", len(D.champions()), "英雄 /", len(D.items()), "装备 /",
          len(D.augments()), "海克斯；推荐首项 =", s[0].item.name)


def main(argv: list[str] | None = None) -> None:
    import sys
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(prog="advisor")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="跑一个固定的示例对局并打印推荐")
    sub.add_parser("selftest", help="数据与计算自检")
    sub.add_parser("preview", help="把悬浮窗弹出来看一眼（示例数据）")
    sub.add_parser("doctor", help="检查 OCR / 官方数据 / 统计分段")
    sub.add_parser("audit", help="自检：确认只截屏，不读内存/不注入/不模拟按键/不联网")
    rp = sub.add_parser("route", help="英雄路线：首抢海克斯 + 后续倾向 + 出装顺序")
    rp.add_argument("hero", help="英雄名（简称或称号）")
    rp.add_argument("--level", type=int, default=1)
    rp.add_argument("--offer", help="当前三选一，逗号分隔；不给就排全池")
    rp.add_argument("--enemies", help="对面英雄，逗号分隔，可留空")
    args = ap.parse_args(argv)
    if args.cmd == "demo":
        demo()
    elif args.cmd == "selftest":
        selftest()
    elif args.cmd == "route":
        route_cmd(args)
    elif args.cmd == "preview":
        preview()
    elif args.cmd == "doctor":
        doctor()
    elif args.cmd == "audit":
        audit()


if __name__ == "__main__":
    main()
