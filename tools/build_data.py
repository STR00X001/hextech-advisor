"""把 raw/ 下的原始资料整理成程序用的紧凑数据。

输入（data/raw/）：
  items_dd.json      Data Dragon 装备（含 stats / gold / maps）
  champs_dd.json     Data Dragon 英雄列表（中文名 + tags）
  champs_raw.json    CommunityDragon 英雄列表（roles，用来补充定位）
  meraki_champs.json Meraki 英雄资料（真实成长值 + 技能数值）

输出（data/）：
  items.json         可在海克斯大乱斗（map 12）购买的装备 + 解析后的属性/被动标记
  champions.json     英雄基础属性 + 定位 + 中文名
  kits.json          每个英雄 Q/W/E/R 的冷却、基础伤害、AD/AP 系数
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data"

STAT_KEYS = {
    "FlatHPPoolMod": "hp",
    "FlatPhysicalDamageMod": "ad",
    "FlatMagicDamageMod": "ap",
    "FlatArmorMod": "armor",
    "FlatSpellBlockMod": "mr",
    "FlatCritChanceMod": "crit",
    "PercentAttackSpeedMod": "as_pct",
    "PercentMovementSpeedMod": "ms_pct",
    "FlatMovementSpeedMod": "ms",
    "FlatMPPoolMod": "mana",
    "PercentLifeStealMod": "lifesteal",
    "FlatHPRegenMod": "hp_regen",
    "FlatMPRegenMod": "mp_regen",
}

TAG_ZH = {
    "Damage": "攻击力", "SpellDamage": "法术强度", "Health": "生命值", "Armor": "护甲",
    "SpellBlock": "魔抗", "AttackSpeed": "攻速", "CriticalStrike": "暴击", "Mana": "法力值",
    "CooldownReduction": "冷却缩减", "AbilityHaste": "技能急速", "LifeSteal": "生命偷取",
    "SpellVamp": "法术吸血", "OnHit": "攻击特效", "NonbootsMovement": "移速", "Boots": "鞋子",
    "Slow": "减速", "Consumable": "消耗品", "GoldPer": "金币", "Aura": "光环",
    "Active": "主动", "MagicPenetration": "法术穿透", "ArmorPenetration": "护甲穿透",
}


def load(name: str):
    with open(RAW / name, encoding="utf-8") as f:
        return json.load(f)


def parse_ah(desc: str) -> float:
    # ddragon 的描述是 "<attention>10</attention> 技能急速"，先去掉标签再匹配
    clean = re.sub(r"<[^>]+>", "", desc or "")
    m = re.search(r"(\d+)\s*技能急速", clean)
    return float(m.group(1)) if m else 0.0


def strip_html(s: str) -> str:
    s = re.sub(r"<br\s*/?>", " ", s or "")
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s)).strip()


def item_flags(desc: str) -> dict:
    d = desc or ""
    flags = {
        "grievous": "重伤" in d,
        "shieldbreak": ("护盾" in d and ("削减" in d or "减少" in d)),
        "armor_pen_pct": bool(re.search(r"(\d+)%\s*护甲穿透", d)),
        "magic_pen_pct": bool(re.search(r"(\d+)%\s*法术穿透", d)),
        "onhit": "攻击特效" in d,
        "spellblade": "咒刃" in d,
        "omnivamp": "全能吸血" in d,
        "heal_shield_power": ("治疗" in d and "护盾强度" in d),
    }
    m = re.search(r"(\d+)%\s*护甲穿透", d)
    if m:
        flags["armor_pen_value"] = int(m.group(1))
    m = re.search(r"(\d+)%\s*法术穿透", d)
    if m:
        flags["magic_pen_value"] = int(m.group(1))
    return flags


def _ah_by_name() -> dict[str, float]:
    """从 CommunityDragon 的描述里补技能急速（Data Dragon 的描述有时缺字段）。"""
    out = {}
    try:
        raw = load("items_raw.json")
    except Exception:
        return out
    for r in raw:
        name = r.get("name") or ""
        desc = re.sub(r"<[^>]+>", " ", r.get("description") or "")
        m = re.search(r"(\d+)\s*技能急速", desc)
        if name and m:
            out[name] = max(out.get(name, 0.0), float(m.group(1)))
    return out


def build_items() -> list[dict]:
    data = load("items_dd.json")["data"]
    ah_fix = _ah_by_name()
    out = []
    for iid, it in data.items():
        gold = it.get("gold") or {}
        if not gold.get("purchasable") or gold.get("total", 0) < 1000:
            continue
        if not (it.get("maps") or {}).get("12"):
            continue
        if it.get("consumed"):
            continue
        stats = it.get("stats") or {}
        rec = {
            "id": int(iid),
            "name": it.get("name", ""),
            "cost": int(gold.get("total", 0)),
            "tags": [TAG_ZH.get(t, t) for t in it.get("tags", [])],
            "desc": strip_html(it.get("description", ""))[:400],
            "ah": parse_ah(it.get("description", "")) or ah_fix.get(it.get("name", ""), 0.0),
        }
        for k, v in stats.items():
            key = STAT_KEYS.get(k)
            if key:
                rec[key] = float(v)
        rec.update(item_flags(it.get("description", "")))
        if not any(rec.get(k) for k in ("ad", "ap", "hp", "armor", "mr", "as_pct", "crit", "ah", "mana")):
            continue
        out.append(rec)
    out.sort(key=lambda r: (-r["cost"], r["name"]))
    return out


def build_champions() -> list[dict]:
    dd = load("champs_dd.json")["data"]
    cd = {c.get("alias"): c for c in load("champs_raw.json") if c.get("alias")}
    mer = load("meraki_champs.json")
    out = []
    for key, c in dd.items():
        m = mer.get(key)
        if not m:
            continue
        s = m.get("stats") or {}

        def flat(k):
            return (s.get(k) or {}).get("flat", 0.0)

        def lvl(k):
            return (s.get(k) or {}).get("perLevel", 0.0)

        roles = [r for r in (cd.get(key, {}).get("roles") or [])]
        short = (cd.get(key, {}) or {}).get("description") or c["name"]
        out.append({
            "key": key,
            "id": int(c["key"]) if str(c.get("key", "")).isdigit() else None,
            "name": c["name"],
            "short": short,
            "tags": c.get("tags", []),
            "roles": roles,
            "hp": flat("health"), "hp_lvl": lvl("health"),
            "mp": flat("mana"), "mp_lvl": lvl("mana"),
            "ad": flat("attackDamage"), "ad_lvl": lvl("attackDamage"),
            "armor": flat("armor"), "armor_lvl": lvl("armor"),
            "mr": flat("magicResistance"), "mr_lvl": lvl("magicResistance"),
            "as": flat("attackSpeed"),
            "as_pct_lvl": 2.0,
            "ms": flat("movespeed"),
            "range": flat("attackRange"),
        })
    # 攻速成长不在 meraki 的 attackSpeedRatio 里，用 Data Dragon 的 attackspeedperlevel（这个字段是准的）
    for rec in out:
        d = dd.get(rec["key"], {}).get("stats", {})
        rec["as_pct_lvl"] = float(d.get("attackspeedperlevel") or 0.0)
        rec["as"] = float(d.get("attackspeed") or rec["as"] or 0.625)
    out.sort(key=lambda r: r["name"])
    return out


DMG_ATTR = re.compile(r"damage|伤害", re.I)


def ability_model(ab: dict) -> dict:
    """从 Meraki 的一条技能里取：冷却、基础伤害（最高等级）、AD/AP 系数。"""
    if not isinstance(ab, dict):
        return {}
    cds = []
    for mod in (ab.get("cooldown") or {}).get("modifiers", []):
        vals = [v for v in mod.get("values", []) if isinstance(v, (int, float))]
        if vals:
            cds.append(max(vals))
    cd = max(cds) if cds else 0.0
    best = None
    for eff in ab.get("effects", []) or []:
        for lv in eff.get("leveling", []) or []:
            attr = lv.get("attribute", "") or ""
            if not DMG_ATTR.search(attr):
                continue
            base, adr, apr, badr = 0.0, 0.0, 0.0, 0.0
            ok = False
            for mod in lv.get("modifiers", []) or []:
                vals = [v for v in mod.get("values", []) if isinstance(v, (int, float))]
                if not vals:
                    continue
                unit = (mod.get("units") or [""])[0] or ""
                u = unit.lower()
                if "%" in u:
                    if "bonus ad" in u:
                        badr += vals[-1] / 100.0
                    elif " ap" in u or u.startswith("ap"):
                        apr += vals[-1] / 100.0
                    elif "ad" in u:
                        adr += vals[-1] / 100.0
                    continue
                base += vals[-1]
                ok = True
            if not ok:
                continue
            total = base + adr * 100 + apr * 100
            if best is None or total > best["_score"]:
                best = {"base": base, "ad_ratio": adr, "ap_ratio": apr,
                        "bonus_ad_ratio": badr, "damage_type": ab.get("damageType", "") or "",
                        "attr": attr, "_score": total}
    if best is None:
        best = {"base": 0.0, "ad_ratio": 0.0, "ap_ratio": 0.0, "bonus_ad_ratio": 0.0,
                "damage_type": ab.get("damageType", "") or "", "attr": "", "_score": 0}
    best.pop("_score", None)
    best["cooldown"] = cd
    best["name"] = ab.get("name", "")
    return best


def build_kits() -> dict:
    mer = load("meraki_champs.json")
    kits = {}
    for key, c in mer.items():
        ab = c.get("abilities") or {}
        kit = {}
        for slot in ("Q", "W", "E", "R"):
            parts = ab.get(slot) or []
            models = [ability_model(p) for p in parts if isinstance(p, dict)]
            models = [m for m in models if m and (m.get("base") or m.get("ad_ratio") or m.get("ap_ratio"))]
            if not models:
                continue
            # 一个大招可能有多段，取伤害最高的一段做代表
            models.sort(key=lambda m: -(m["base"] + m["ad_ratio"] * 60 + m["ap_ratio"] * 80))
            kit[slot] = models[0]
        if kit:
            kits[key] = kit
    return kits


def main() -> None:
    items = build_items()
    champs = build_champions()
    kits = build_kits()
    (OUT / "items.json").write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "champions.json").write_text(json.dumps(champs, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "kits.json").write_text(json.dumps(kits, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"items={len(items)} champions={len(champs)} kits={len(kits)}")
    have = [c["key"] for c in champs if c["key"] in kits]
    print(f"有技能数据的英雄={len(have)}/{len(champs)}")


if __name__ == "__main__":
    main()
