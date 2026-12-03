"""拉一次腾讯官方公开数据快照：每个英雄的海克斯评级、出装、技能加点。

来源：game.gtimg.cn（英雄列表）+ mlol.qt.qq.com/go/battle_info/odp_proxy（单英雄统计）
只读一次，落盘成 data/official.json，之后离线用。
"""
from __future__ import annotations

import json
import ssl
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "official.json"
HEAD = {"User-Agent": "Mozilla/5.0", "Referer": "https://101.qq.com/"}
GT = "https://game.gtimg.cn/images/lol/act/img"
ODP = "https://mlol.qt.qq.com/go/battle_info/odp_proxy"
SKILL = {"1": "Q", "2": "W", "3": "E", "4": "R"}


CTX = ssl.create_default_context()
try:                      # 本机有代理/自签证书时退回不校验，只用于公开静态数据
    import urllib.request as _u
    _u.urlopen(urllib.request.Request(f"{GT}/js/heroList/hero_list.js", headers=HEAD), timeout=10, context=CTX)
except Exception:
    CTX = ssl._create_unverified_context()


def get(url: str) -> dict:
    req = urllib.request.Request(url, headers=HEAD)
    with urllib.request.urlopen(req, timeout=25, context=CTX) as r:
        return json.loads(r.read().decode("utf-8"))


def field_values(raw: dict) -> dict:
    fv = (raw.get("data") or {}).get("_fieldValues") or {}
    out = {}
    for v in fv.values():
        try:
            d = json.loads(v) if isinstance(v, str) else v
        except Exception:
            continue
        if isinstance(d, dict):
            out.update(d)
    return out


def seq(s: str) -> list[str]:
    return [SKILL.get(x, x) for x in str(s or "").split("&") if x]


def parse(hero_id: str) -> dict:
    raw = get(f"{ODP}/fuwen_hero_rank?championid={hero_id}")
    fv = field_values(raw)
    builds = {}
    full = []
    for rec in str(fv.get("itemover_rec", "")).split(";"):
        f = rec.split("_")
        if len(f) >= 4:
            full.append({"items": [x for x in f[1].split(",") if x],
                         "pick": float(f[2] or 0), "win": float(f[3] or 0)})
    builds["full"] = full[:5]
    try:
        core_raw = json.loads(fv.get("itemcore_json") or "{}")
    except Exception:
        core_raw = {}
    builds["core"] = [{"items": [x for x in str(v.get("itemcore", "")).split("&") if x],
                       "win": int(v.get("winrate") or 0) / 10000,
                       "pick": int(v.get("showrate") or 0) / 10000}
                      for _, v in sorted(core_raw.items(), key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0)][:5]
    start = []
    for rec in str(fv.get("itemout", "")).split("#"):
        f = rec.split("$")
        if len(f) >= 3:
            start.append({"items": [x.strip() for x in f[0].split(",") if x.strip()],
                          "pick": float(f[1] or 0), "win": float(f[2] or 0)})
    builds["start"] = start[:5]
    skills = []
    try:
        skill_raw = json.loads(fv.get("skill_json") or "{}")
    except Exception:
        skill_raw = {}
    for _, v in sorted(skill_raw.items(), key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0):
        seqs = []
        for _, s in sorted((v.get("sks") or {}).items(), key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0):
            seqs.append({"seq": seq(s.get("sk")), "games": int(s.get("sk_s") or 0),
                         "win": int(s.get("sk_w") or 0) / 10000})
        skills.append({"max": seq(v.get("qwe")), "games": int(v.get("qwe_s") or 0),
                       "win": int(v.get("qwe_w") or 0) / 10000, "sequences": seqs[:3]})
    augments = []
    for section in str(fv.get("augment_json_irank", "")).split("&"):
        key, _, body = section.partition(":")
        for rec in body.split("#"):
            f = rec.split("|")
            if len(f) >= 6:
                augments.append({"id": f[2], "rank": int(f[0]) if f[0].isdigit() else None,
                                 "tier": f[5].strip() or None, "pick": float(f[4] or 0),
                                 "rarity": key if key != "255" else None})
    return {"date": str(fv.get("dtstatdate", "")), "builds": builds,
            "skills": skills, "augments": augments[:40]}


def main() -> None:
    heroes = get(f"{GT}/js/heroList/hero_list.js").get("hero", [])
    ids = [str(h["heroId"]) for h in heroes if h.get("heroId")]
    out = {}
    for i, hid in enumerate(ids, 1):
        try:
            out[hid] = parse(hid)
        except Exception as exc:
            print(f"skip {hid}: {exc}", file=sys.stderr)
        if i % 20 == 0:
            print(f"{i}/{len(ids)}", flush=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("saved", OUT, len(out), "heroes", round(OUT.stat().st_size / 1024), "KB")


if __name__ == "__main__":
    main()
