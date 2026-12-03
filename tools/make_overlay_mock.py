"""生成悬浮窗的界面预览图（把真实推荐数据画到真实游戏画面上）。

只用来给人看效果，不参与运行：
  python tools/make_overlay_mock.py
输出 docs/overlay_in_game.png 和 docs/overlay_states.png
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from advisor import data as D, engine as E, live, winrate as W  # noqa: E402

BG = (15, 17, 22)
FG = (232, 234, 240)
DIM = (138, 144, 160)
ACCENT = (110, 168, 254)
WARN = (245, 165, 36)
OK = (61, 220, 151)
BORDER = (36, 40, 56)
BTN = (29, 35, 51)
CHIP = (21, 26, 36)
CHIP_ON = (35, 43, 61)

CN = "/System/Library/Fonts/Hiragino Sans GB.ttc"
MONO = "/System/Library/Fonts/Menlo.ttc"


def font(path: str, size: int):
    return ImageFont.truetype(path, size)


def scenario():
    me = D.find_champion("亚索")
    items = [D.find_item(n) for n in ("无尽之刃", "破败王者之刃")]
    augs = ["暴击律动", "回归基本功"]
    enemies = [
        E.Enemy(D.find_champion("德玛西亚之力"), 13, [D.find_item("日炎斗篷"), D.find_item("荆棘之甲")], ["坦克引擎"]),
        E.Enemy(D.find_champion("光辉女郎"), 13, [D.find_item("卢登的回声")], ["尤里卡"]),
        E.Enemy(D.find_champion("虚空之女"), 13, [D.find_item(n) for n in
                                                ("无尽之刃", "破败王者之刃", "三相之力", "狂徒铠甲", "死亡之舞", "振奋盔甲")], ["珠光护手"]),
        E.Enemy(D.find_champion("殇之木乃伊"), 13, [D.find_item("日炎斗篷")], []),
        E.Enemy(D.find_champion("影流之主"), 13, [D.find_item("幽梦之灵")], ["秘术冲拳"]),
    ]
    snap = live.Snapshot("亚索", 13, ("无尽之刃", "破败王者之刃"), tuple(augs),
                         tuple((e.champ.short, tuple(i.name for i in e.items), tuple(e.augments)) for e in enemies), ())
    res = live.compute_snapshot(snap)
    return me, items, augs, enemies, res


def panel(res, status, status_color, width=340) -> Image.Image:
    rows = res.suggestions[:3]
    h = 294
    img = Image.new("RGBA", (width, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    d.rounded_rectangle([0, 0, width - 1, h - 1], radius=10, fill=BG + (236,), outline=BORDER + (255,), width=1)

    f_title = font(CN, 13)
    f_body = font(CN, 12)
    f_small = font(CN, 10)
    f_mono = font(CN, 10)      # 中英混排统一用中文字体，避免豆腐块
    f_mono_s = font(CN, 9)

    x, y = 10, 8
    d.text((x, y), "海克斯助手", font=f_title, fill=ACCENT)
    for i, t in enumerate(("✕", "穿透", "实")):
        d.text((width - 20 - i * 34, y + 1), t, font=f_small, fill=DIM)
    y += 20
    d.text((x, y), status, font=f_body, fill=status_color)
    y += 16
    d.text((x, y), "英雄胜率 58.6% · 排名 1/173", font=f_mono, fill=ACCENT)
    y += 15
    offer_txt = "三选一：回归基本功 60.3%(+1.9)  暴击律动 56.7%(-1.7)  珠光护手 54.2%(-4.3)"
    line, for_line = "", []
    for ch in offer_txt:
        if d.textlength(line + ch, font=f_mono_s) > width - 20:
            for_line.append(line); line = ""
        line += ch
    for_line.append(line)
    for t in for_line[:2]:
        d.text((x, y), t, font=f_mono_s, fill=FG)
        y += 12
    d.text((x, y), "队友评级：上等马 盖伦 · 下等马 拉克丝｜最弱：卡莎（下等马）", font=f_mono_s, fill=WARN)
    y += 12
    d.text((x, y), "对面评级：卡莎 上等马 · 劫 中等马 · 阿木木 劣马", font=f_mono_s, fill=(224, 138, 138))
    y += 12
    d.text((x, y), f"实时 {res.elapsed_ms:.0f}ms", font=f_mono_s, fill=DIM)
    y += 14
    if res.win_prob is not None:
        d.text((x, y), f"模型胜率 {res.win_prob*100:.0f}%  （人均强度比 {res.power_ratio:.2f}）",
               font=f_mono, fill=ACCENT)
    y += 16
    if res.six_items:
        d.text((x, y), "⚠ 六神装：" + "、".join(res.six_items), font=f_small, fill=WARN)
    y += 16
    d.line([(x, y), (width - x, y)], fill=BORDER)
    y += 7
    d.text((x, y), "我方：亚索 Lv13 · 2 件装备 · 2 个海克斯", font=f_small, fill=FG)
    y += 15
    d.text((x, y), "对面：5/5 已登记 · 5 个对方海克斯", font=f_small, fill=DIM)
    y += 16
    chips = ["盖伦·中", "拉克丝·下", "卡莎·上", "阿木木·劣", "劫·中"]
    cx = x
    for c in chips:
        tw = d.textlength(c, font=f_small) + 10
        d.rounded_rectangle([cx, y, cx + tw, y + 16], radius=4, fill=CHIP_ON)
        d.text((cx + 5, y + 2), c, font=f_small, fill=FG)
        cx += tw + 4
    y += 22
    for i, s in enumerate(rows):
        color = FG if i == 0 else DIM
        d.text((x, y), f"{i+1}. {s.item.name}", font=f_mono, fill=color)
        d.text((x + 150, y), f"{s.score:+.2f}", font=f_mono, fill=color)
        d.text((x + 192, y), f"击杀{s.ttk_gain*100:+.0f}%  生存{s.ehp_gain*100:+.0f}%", font=f_mono_s, fill=color)
        y += 15
    y += 2
    d.rounded_rectangle([x, y, x + 72, y + 22], radius=5, fill=BTN)
    d.text((x + 10, y + 5), "登记对面", font=f_small, fill=FG)
    d.rounded_rectangle([x + 78, y, x + 150, y + 22], radius=5, fill=BTN)
    d.text((x + 88, y + 5), "算下一件", font=f_small, fill=FG)
    d.text((width - 34, y + 5), "隐藏", font=f_small, fill=DIM)
    d.text((width - 14, h - 16), "◢", font=f_small, fill=(74, 81, 112))
    return img


def main() -> None:
    me, items, augs, enemies, res = scenario()
    base = Image.open("/tmp/vid/full_300.jpg").convert("RGB")
    overlay = panel(res, "已复活 · 按 Tab 看对面 → 点「登记」", OK)
    shadow = Image.new("RGBA", overlay.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([0, 0, *overlay.size], radius=10, fill=(0, 0, 0, 120))
    x = base.width - overlay.width - 24
    y = base.height - overlay.height - 118
    base = base.convert("RGBA")
    base.alpha_composite(shadow, (x + 3, y + 4))
    base.alpha_composite(overlay, (x, y))
    out = ROOT / "docs" / "overlay_in_game.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    base.convert("RGB").save(out, quality=92)

    # 三种状态并排
    variants = [
        ("已复活 · 按 Tab 看对面 → 点「登记」", OK),
        ("死亡 · 按 Tab 看对面，复活后点「登记」", WARN),
        ("三选一 · 打开「路线」页填三个选项（自动识别待接 OCR）", ACCENT),
    ]
    imgs = [panel(res, t, c) for t, c in variants]
    w = sum(i.width for i in imgs) + 20 * (len(imgs) + 1)
    h = max(i.height for i in imgs) + 40
    canvas = Image.new("RGB", (w, h), (18, 20, 26))
    cx = 20
    for im in imgs:
        canvas.paste(im.convert("RGB"), (cx, 20))
        cx += im.width + 20
    canvas.save(ROOT / "docs" / "overlay_states.png", quality=92)
    print("saved", out, canvas.size)


if __name__ == "__main__":
    main()
