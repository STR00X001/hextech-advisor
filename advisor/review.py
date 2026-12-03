"""赛后复盘：把一局的 events.jsonl 变成一份 markdown。

不依赖任何在线服务：所有结论都来自时间轴里记录的事件与快照。
如果以后接了 LLM，可以把这份 markdown 丢给它润色，但数字仍然以这里为准。
"""
from __future__ import annotations

from collections import Counter


def _fmt_t(sec: float) -> str:
    m, s = divmod(int(sec), 60)
    return f"{m:02d}:{s:02d}"


def build(events: list[dict], title: str = "本局复盘", out_dir=None) -> str:
    if not events:
        return f"# {title}\n\n没有记录到事件。\n"
    t0 = events[0]["t"]
    counts = Counter(e["kind"] for e in events)
    lines = [f"# {title}", ""]
    lines.append(f"- 时长：{_fmt_t(events[-1]['t'] - t0)}")
    lines.append(f"- 事件：死亡 {counts.get('death', 0)} · 三选一 {counts.get('cards', 0)} · "
                 f"计分板 {counts.get('scoreboard', 0)} · 实时重算 {counts.get('live', 0)}")
    lines.append("")

    # 三选一时刻 + 当时推荐
    picks = [e for e in events if e["kind"] == "cards"]
    if picks:
        lines.append("## 三选一节点")
        for i, ev in enumerate(picks, 1):
            t = _fmt_t(ev["t"] - t0)
            nxt = next((e for e in events if e["kind"] == "live" and e["t"] >= ev["t"]), None)
            top = nxt["data"].get("top") if nxt else None
            rec = "、".join(f"{n}" for _, n, _ in top[:3]) if top else "当时没有算完"
            lines.append(f"{i}. {t} 推荐：{rec}")
        lines.append("")

    # 胜率曲线（按记录点抽样）
    wins = [(e["t"] - t0, e["data"]["win"]) for e in events
            if e["kind"] == "live" and e["data"].get("win") is not None]
    if wins:
        lines.append("## 胜率变化")
        step = max(1, len(wins) // 8)
        lines.append("  ".join(f"{_fmt_t(t)}:{w * 100:.0f}%" for t, w in wins[::step]))
        lines.append("")

    # 状态完整性
    snaps = [e for e in events if e["kind"] == "state"]
    if snaps:
        last = snaps[-1]["data"]["state"]
        enemies = last.get("enemies") or []
        filled = sum(1 for e in enemies if e.get("champ"))
        lines.append("## 登记完整性")
        lines.append(f"- 我方：{last.get('champ') or '未登记'}，装备 {len([i for i in last.get('items', []) if i])} 件，"
                     f"海克斯 {len(last.get('augments') or [])} 个")
        lines.append(f"- 对面：{filled}/5 已登记，共 {sum(len(e.get('augments') or []) for e in enemies)} 个对方海克斯")
        lines.append("")

    a = analyze(events)
    lines.append("## 结论")
    lines.append(f"- 胜负推断：**{a['result']}**（按最后一次模型胜率）")
    if a["turning"]:
        lines.append("- 翻盘点：")
        for tp in a["turning"]:
            arrow = "↓" if tp["delta"] < 0 else "↑"
            lines.append(f"  - {_fmt_t(tp['t'] - t0)} {arrow} {abs(tp['delta']) * 100:.0f} 个百分点"
                         f"（{tp['from'] * 100:.0f}% → {tp['to'] * 100:.0f}%），附近死亡 {tp['deaths']} 次")
    if a["hero"]:
        lines.append(f"- 功臣：{a['hero']['name']}（{a['hero']['tier']}，{a['hero']['reason']}）")
    if a["sinner"]:
        lines.append(f"- 罪人：{a['sinner']['name']}（{a['sinner']['tier']}，{a['sinner']['reason']}）")
    if a["scapegoat"]:
        lines.append(f"- 背锅人：{a['scapegoat']['name']}（输局时取本队最差）")
    elif a["result"] == "胜":
        lines.append("- 背锅人：本局赢了，不找人背锅")
    lines.append("")

    if out_dir is not None:
        try:
            from pathlib import Path
            png = Path(out_dir) / "winrate.png"
            if chart(events, png):
                lines.append("## 胜率曲线")
                lines.append(f"![win rate]({png.name})")
                lines.append("")
        except Exception:
            pass

    lines.append("## 数据完整性检查")
    lines.append("- 时间轴记录每个实时推荐的状态哈希，可用 `timeline.drift_check` 重算比对；")
    lines.append("- 如果资料库更新过，重算结果与当时记录不一致会被标成「数据漂移」。")
    return "\n".join(lines) + "\n"


def read_session(path) -> str:
    from . import timeline
    from pathlib import Path
    return build(timeline.load(path), out_dir=Path(path).parent)


# ---------------------------------------------------------------- 复盘分析

def _curve(events):
    return [(e["t"], e["data"]["win"]) for e in events
            if e["kind"] == "live" and e["data"].get("win") is not None]


def analyze(events: list[dict]) -> dict:
    """从时间轴里提炼：胜负推断、翻盘点、功臣、罪人、背锅人。"""
    curve = _curve(events)
    out = {"result": "未知", "curve": curve, "turning": [], "hero": None,
           "sinner": None, "scapegoat": None}
    if curve:
        out["result"] = "胜" if curve[-1][1] >= 0.5 else "负"

    # 翻盘点：相邻采样里胜率变化最大的一段（至少 8 个百分点）
    swings = []
    for (t0, w0), (t1, w1) in zip(curve, curve[1:]):
        swings.append((w1 - w0, t0, t1, w0, w1))
    swings.sort()
    for dw, t0, t1, w0, w1 in (swings[:2] if out["result"] == "负" else swings[-2:]):
        if abs(dw) >= 0.08:
            near = [e for e in events if e["kind"] == "death" and t0 - 5 <= e["t"] <= t1 + 5]
            out["turning"].append({
                "t": t0, "delta": dw, "from": w0, "to": w1,
                "deaths": len(near),
                "kind": "崩" if dw < 0 else "起",
            })

    # 选手表现：用最后一帧状态 + 马评级
    snaps = [e for e in events if e["kind"] == "state"]
    if snaps:
        st = snaps[-1]["data"]["state"]
        try:
            from . import horses, data as D
            players = []
            me = D.find_champion(st.get("champ") or "")
            if me:
                players.append(horses.HorsePlayer("我", me, st.get("level", 13), [], [], (0, 0, 0), True, True))
            for a in st.get("allies") or []:
                c = D.find_champion(a.get("champ") or "")
                if c:
                    players.append(horses.HorsePlayer(c.short, c, st.get("level", 13), [], [],
                                                      _kda(a.get("kda")), True, False))
            for e in st.get("enemies") or []:
                c = D.find_champion(e.get("champ") or "")
                if c:
                    players.append(horses.HorsePlayer(c.short, c, st.get("level", 13), [], [],
                                                      _kda(e.get("kda")), False, False))
            ratings = horses.rate(players) if len(players) > 1 else []
            allies = [r for r in ratings if r.ally and not r.is_me]
            if allies:
                best = max(allies, key=lambda r: r.score)
                worst = min(allies, key=lambda r: r.score)
                out["hero"] = {"name": best.name, "tier": best.tier, "reason": best.reason}
                out["sinner"] = {"name": worst.name, "tier": worst.tier, "reason": worst.reason}
                out["scapegoat"] = out["sinner"] if out["result"] == "负" else None
        except Exception:
            pass
    return out


def _kda(text) -> tuple[int, int, int]:
    try:
        k, d, a = [int(x) for x in str(text or "0/0/0").split("/")[:3]]
        return k, d, a
    except Exception:
        return 0, 0, 0


def chart(events, out_path) -> str | None:
    """画胜率曲线 PNG；没有采样点就返回 None。"""
    curve = _curve(events)
    if len(curve) < 2:
        return None
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    t0 = curve[0][0]
    xs = [(t - t0) / 60 for t, _ in curve]
    ys = [w * 100 for _, w in curve]
    fig, ax = plt.subplots(figsize=(7, 2.6), dpi=150)
    ax.plot(xs, ys, color="#6ea8fe", linewidth=1.8)
    ax.axhline(50, color="#8a90a0", linewidth=0.8, linestyle="--")
    ax.fill_between(xs, ys, 50, where=[y >= 50 for y in ys], color="#3ddc97", alpha=0.18)
    ax.fill_between(xs, ys, 50, where=[y < 50 for y in ys], color="#e06c6c", alpha=0.18)
    ax.set_ylim(0, 100)
    ax.set_xlabel("min")
    ax.set_ylabel("%")
    ax.set_title("win probability (model)")
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)
    return str(out_path)
