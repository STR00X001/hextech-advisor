"""选人界面读英雄：OCR 文本 → 英雄名匹配 → 敌我 5v5。

和 aramhex 的做法一致：识别只在选人阶段做一次，进游戏前就把十个英雄填好。
本模块只负责「文本 → 英雄」这一步，截图与 OCR 由 ocr.read() 提供。
"""
from __future__ import annotations

import difflib

from .. import data as D


def _names() -> list[str]:
    out = []
    for c in D.champions():
        for n in (c.short, c.name, c.key):
            if n:
                out.append(n)
    return out


def read_names(texts: list[str], cutoff: float = 0.72) -> list[str]:
    """把 OCR 出来的文本行匹配成英雄简称，按出现顺序去重。"""
    pool = _names()
    by_alias = {}
    for c in D.champions():
        for n in (c.short, c.name, c.key):
            if n:
                by_alias[n.lower()] = c.short
    found = []
    for raw in texts:
        t = (raw or "").strip()
        if not t:
            continue
        hit = by_alias.get(t.lower())
        if not hit:
            close = difflib.get_close_matches(t, pool, n=1, cutoff=cutoff)
            hit = by_alias.get(close[0].lower()) if close else None
        if hit and hit not in found:
            found.append(hit)
    return found


def split_teams(names: list[str]) -> tuple[list[str], list[str]]:
    """默认按读到顺序前 5 个是我方、后 5 个是对面；不足 10 个时按一半切。"""
    if len(names) >= 10:
        return names[:5], names[5:10]
    half = len(names) // 2
    return names[:half], names[half:]


def apply_to_state(names: list[str], state) -> None:
    """把识别结果写进 AdviceState（我 = 第一个，队友 4 个，对面 5 个）。"""
    allies, enemies = split_teams(names)
    if allies:
        state.champ = allies[0]
    for i, n in enumerate(allies[1:5]):
        if i < len(state.allies):
            state.allies[i].champ = n
    for i, n in enumerate(enemies[:5]):
        if i < len(state.enemies):
            state.enemies[i].champ = n
