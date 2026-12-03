"""实时重算：状态一变就重算，没变就跳过。

设计成 aramhex 那种「常驻观察循环」的形态：
  · 单独线程，固定节拍（默认 400ms）检查状态快照是否变化
  · 用快照 key 做去重，只有英雄/等级/装备/海克斯/对面登记/三选一变了才真算
  · 计算期间不阻塞界面，结果通过回调线程安全地送回主线程
  · 每次都记录耗时，界面可以显示「实时 · 56ms」

这样玩家在面板里改任何一个格子，悬浮窗上的推荐会在半秒内跟着变，
而不是点了按钮才动。
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from . import data as D
from . import engine as E
from . import prior as P
from . import route as R
from . import synergy
from . import winrate as W


@dataclass
class Snapshot:
    champ: str
    level: int
    items: tuple[str, ...]
    augments: tuple[str, ...]
    enemies: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...]
    offer: tuple[str, ...] = ()

    def key(self) -> str:
        raw = json.dumps([self.champ, self.level, self.items, self.augments,
                          self.enemies, self.offer], ensure_ascii=False)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()


@dataclass
class LiveResult:
    key: str
    elapsed_ms: float
    at: float
    suggestions: list[E.Suggestion] = field(default_factory=list)
    route: R.Route | None = None
    win_prob: float | None = None
    power_ratio: float = 1.0
    six_items: list[str] = field(default_factory=list)
    error: str = ""


def compute_snapshot(snap: Snapshot, prior: P.Prior | None = None) -> LiveResult:
    t0 = time.perf_counter()
    champ = D.find_champion(snap.champ) if snap.champ else None
    if champ is None:
        return LiveResult(snap.key(), 0.0, time.time(), error="未选英雄")
    prior = prior or P.load()
    items = [i for i in (D.find_item(n) for n in snap.items if n) if i]
    enemies: list[E.Enemy] = []
    for name, e_items, e_augs in snap.enemies:
        c = D.find_champion(name) if name else None
        if c is None:
            continue
        its = [i for i in (D.find_item(n) for n in e_items if n) if i]
        enemies.append(E.Enemy(c, snap.level, its, list(e_augs)))
    weights = synergy.my_weights(list(snap.augments))
    mine = E.totals(champ, snap.level, items, weights)
    sugg = E.recommend(mine, champ, snap.level, enemies, items,
                       my_augments=list(snap.augments), prior=prior, top_n=5)
    plan = R.plan_route(champ, snap.level, owned_items=items,
                        augments=list(snap.augments), enemies=enemies,
                        offer=list(snap.offer) or None)

    # 动态胜率：我方 + 对面都按当前登记估强度；对面没登记全时只作参考
    my_view = W.PlayerView(champ, snap.level, items, list(snap.augments))
    enemy_views = [W.PlayerView(e.champ, e.level, e.items, list(e.augments))
                   for e in enemies]
    wp = W.team_win_prob([my_view], enemy_views) if enemy_views else None
    six = W.six_item_enemies(enemy_views)
    return LiveResult(snap.key(), (time.perf_counter() - t0) * 1000.0, time.time(),
                      sugg, plan,
                      win_prob=wp.prob if wp else None,
                      power_ratio=wp.ratio if wp else 1.0,
                      six_items=six)


class LiveEngine(threading.Thread):
    def __init__(self, get_snapshot: Callable[[], Snapshot],
                 on_result: Callable[[LiveResult], None],
                 interval_ms: int = 400):
        super().__init__(daemon=True)
        self.get_snapshot = get_snapshot
        self.on_result = on_result
        self.interval = max(0.1, interval_ms / 1000.0)
        self.dirty = threading.Event()
        self.stop_flag = threading.Event()
        self.last_key = ""
        self.last_ms = 0.0
        self.runs = 0

    def mark_dirty(self) -> None:
        self.dirty.set()

    def run(self) -> None:
        while not self.stop_flag.is_set():
            try:
                snap = self.get_snapshot()
                key = snap.key()
                if self.dirty.is_set() or key != self.last_key:
                    self.dirty.clear()
                    res = compute_snapshot(snap)
                    self.last_key = res.key
                    self.last_ms = res.elapsed_ms
                    self.runs += 1
                    self.on_result(res)
            except Exception as exc:            # 单次失败不能让常驻循环死掉
                self.on_result(LiveResult("", 0.0, time.time(), error=f"{type(exc).__name__}: {exc}"))
            self.stop_flag.wait(self.interval)

    def stop(self) -> None:
        self.stop_flag.set()
