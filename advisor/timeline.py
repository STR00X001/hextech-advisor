"""时间轴系统：把每一局发生的事按时间记下来，方便复盘和查数据漂移。

设计要点：
  · 追加式 JSONL，一行一个事件，写到 session 目录；
  · 关键事件：死亡/复活/三选一/计分板/登记变更/每次实时重算（含 top3 与分数）；
  · 每个事件都带「状态快照哈希」，重放时能确认当时的输入没丢；
  · 复盘时用记录的快照重算一遍，和当时存下的分数对比，差太多就报「数据漂移」
    （通常是 data/ 下的资料被更新过，或者代码改过）。
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from .paths import user_dir

BASE = user_dir() / "sessions"


def _hash(obj) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


@dataclass
class Event:
    t: float
    kind: str
    data: dict = field(default_factory=dict)

    def to_line(self) -> str:
        return json.dumps({"t": round(self.t, 3), "kind": self.kind, "data": self.data},
                          ensure_ascii=False)


class Session:
    def __init__(self, root: Path | None = None):
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.dir = (root or BASE) / stamp
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "events.jsonl"
        self.started = time.time()
        self._f = open(self.path, "a", encoding="utf-8")

    def log(self, kind: str, **data) -> Event:
        ev = Event(time.time(), kind, data)
        self._f.write(ev.to_line() + "\n")
        self._f.flush()
        return ev

    def snapshot(self, state_dict: dict, reason: str = "") -> Event:
        return self.log("state", reason=reason, hash=_hash(state_dict), state=state_dict)

    def live(self, res, state_dict: dict) -> Event:
        return self.log(
            "live", state_hash=_hash(state_dict),
            win=round(res.win_prob, 4) if getattr(res, "win_prob", None) is not None else None,
            top=[(s.item.id, s.item.name, round(s.score, 3)) for s in res.suggestions[:3]],
            ms=round(res.elapsed_ms, 1))

    def close(self) -> None:
        try:
            self._f.close()
        except Exception:
            pass


def load(path: Path) -> list[dict]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def drift_check(events: list[dict], recompute) -> list[dict]:
    """用记录的状态快照重算，和当时存的 top3/胜率对比。recompute(state_dict) -> res。"""
    findings = []
    for ev in events:
        if ev["kind"] != "live" or not ev["data"].get("top"):
            continue
        snap = next((e["data"]["state"] for e in events
                     if e["kind"] == "state" and e["data"].get("hash") == ev["data"].get("state_hash")), None)
        if snap is None:
            findings.append({"t": ev["t"], "issue": "找不到对应状态快照"})
            continue
        try:
            res = recompute(snap)
        except Exception as exc:
            findings.append({"t": ev["t"], "issue": f"重算失败：{type(exc).__name__}"})
            continue
        now = [(s.item.id, round(s.score, 3)) for s in res.suggestions[:3]]
        old = [(tid, score) for tid, _, score in ev["data"]["top"]]
        if [x[0] for x in now] != [x[0] for x in old]:
            findings.append({"t": ev["t"], "issue": "推荐顺序变了", "old": old, "now": now})
        elif now and abs(now[0][1] - old[0][1]) > 0.05:
            findings.append({"t": ev["t"], "issue": "分数漂移 > 0.05", "old": old[0], "now": now[0]})
    return findings
