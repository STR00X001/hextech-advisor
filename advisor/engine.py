"""出装计算核心。

模型是「可解释的近似」而不是黑盒：
  1. 我方属性 = 英雄基础(等级成长) + 装备属性 × 海克斯权重
  2. 技能伤害来自 Meraki 的技能表：基础伤害(满级) + AD/AP 系数 × 当前面板
  3. 普攻伤害 = 攻击力 × 攻速 × 暴击期望
  4. 对每个敌人算「击杀时间 = 有效血量 / 实际输出」，取威胁加权平均
  5. 候选装备 = 换上它之后的 Δ击杀速度 / Δ生存 / Δ输出 / 功能性 + 克制加成

所有中间量都能打印，方便核对；没有读游戏内存，也没有联网。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import data as D
from . import prior as P
from . import synergy

# ---------------------------------------------------------------- 属性汇总


@dataclass
class Totals:
    ad: float = 0.0
    ap: float = 0.0
    hp: float = 0.0
    armor: float = 0.0
    mr: float = 0.0
    atk_speed: float = 0.0
    crit: float = 0.0
    ah: float = 0.0
    mana: float = 0.0
    lifesteal: float = 0.0
    heal_shield: float = 0.0
    armor_pen: float = 0.0          # 百分比，0.3 = 30%
    magic_pen: float = 0.0          # 百分比
    flat_ad: float = 0.0            # 额外攻击力（用于 bonus AD 系数）
    onhit_ratio: float = 0.0        # 攻击特效：每下附加最大生命值百分比
    spellblade_ad: float = 0.0      # 咒刃：按基础攻击力的倍率（三相 2.0 / 巫妖 0.75）
    spellblade_ap: float = 0.0      # 咒刃：按法术强度的倍率（巫妖 0.5）
    notes: list[str] = field(default_factory=list)


BASE_CRIT_MULT = 0.75

# 咒刃类装备的系数（基础攻击力倍率, 法术强度倍率）；三项/冰脉只吃基础AD，巫妖还会吃AP
SPELLBLADE = {
    "三相之力": (2.0, 0.0),
    "巫妖之祸": (0.75, 0.5),
    "冰脉护手": (1.0, 0.0),
    "神圣分离者": (1.25, 0.0),
}


def _base(c: D.Champion, level: int) -> dict:
    lv = max(1, min(18, int(level))) - 1
    return {
        "hp": c.hp + c.hp_lvl * lv,
        "mana": c.mp + c.mp_lvl * lv,
        "ad": c.ad + c.ad_lvl * lv,
        "armor": c.hp * 0 + c.armor + c.armor_lvl * lv,
        "mr": c.mr + c.mr_lvl * lv,
        "as": c.as_ * (1 + c.as_pct_lvl * lv / 100.0),
    }


def totals(champ: D.Champion, level: int, items: list[D.Item],
           weights: dict[str, float] | None = None) -> Totals:
    """weights 只作用于装备提供的属性（海克斯让我更看重某些属性时用）。"""
    w = weights or {}
    b = _base(champ, level)
    t = Totals(hp=b["hp"], mana=b["mana"], ad=b["ad"], armor=b["armor"],
               mr=b["mr"], atk_speed=b["as"])
    for it in items:
        t.ad += it.ad * w.get("ad", 1.0)
        t.ap += (it.ap) * w.get("ap", 1.0)
        t.hp += it.hp * w.get("hp", 1.0)
        t.armor += it.armor * w.get("armor", 1.0)
        t.mr += it.mr * w.get("mr", 1.0)
        t.crit += it.crit * w.get("crit", 1.0)
        t.atk_speed += b["as"] * it.as_pct * w.get("as_pct", 1.0)
        t.ah += it.ah * w.get("ah", 1.0)
        t.mana += it.mana * w.get("mana", 1.0)
        t.lifesteal += it.lifesteal
        t.heal_shield += 0.2 if it.heal_shield_power else 0.0
        if it.armor_pen_pct:
            t.armor_pen = min(0.9, t.armor_pen + 0.30 * w.get("pen", 1.0))
        if it.magic_pen_pct:
            t.magic_pen = min(0.9, t.magic_pen + 0.40 * w.get("pen", 1.0))
        if it.onhit:
            t.onhit_ratio += 0.07 * w.get("onhit", 1.0)
        if it.spellblade:
            ad_ratio, ap_ratio = SPELLBLADE.get(it.name, (0.75, 0.0))
            # 咒刃不叠加：只取当前最强的一件
            t.spellblade_ad = max(t.spellblade_ad, ad_ratio * w.get("ad", 1.0))
            t.spellblade_ap = max(t.spellblade_ap, ap_ratio * w.get("ap", 1.0))
    t.flat_ad = max(0.0, t.ad - b["ad"])
    t.crit = min(1.0, t.crit)
    t.atk_speed = min(2.5, t.atk_speed)
    return t


# ---------------------------------------------------------------- 技能模型

ARCHETYPE = {
    "Marksman": dict(aa_share=0.60, base=0.0, ad_ratio=2.6, ap_ratio=0.0, cd=6.0),
    "Mage": dict(aa_share=0.16, base=230.0, ad_ratio=0.0, ap_ratio=1.9, cd=6.0),
    "Assassin": dict(aa_share=0.28, base=200.0, ad_ratio=1.7, ap_ratio=0.4, cd=7.0),
    "Fighter": dict(aa_share=0.45, base=170.0, ad_ratio=1.3, ap_ratio=0.2, cd=7.0),
    "Tank": dict(aa_share=0.30, base=120.0, ad_ratio=0.4, ap_ratio=0.6, cd=8.0),
    "Support": dict(aa_share=0.12, base=110.0, ad_ratio=0.1, ap_ratio=0.9, cd=8.0),
}


def archetype(champ: D.Champion) -> dict:
    for tag in ("Marksman", "Mage", "Assassin", "Fighter", "Tank", "Support"):
        if tag in champ.tags:
            return dict(ARCHETYPE[tag], name=tag)
    return dict(ARCHETYPE["Fighter"], name="Fighter")


def abilities(champ: D.Champion) -> list[dict]:
    """返回 [{slot, base, ad_ratio, ap_ratio, cooldown, damage_type}]，无数据时用定位兜底。"""
    kit = D.kits().get(champ.key)
    if kit:
        out = []
        for slot in ("Q", "W", "E", "R"):
            k = kit.get(slot)
            if not k:
                continue
            out.append({
                "slot": slot, "base": k["base"], "ad_ratio": k["ad_ratio"],
                "ap_ratio": k["ap_ratio"], "bonus_ad_ratio": k.get("bonus_ad_ratio", 0.0),
                "cooldown": max(1.0, k.get("cooldown") or 8.0),
                "damage_type": k.get("damage_type", ""),
            })
        if out:
            return out
    a = archetype(champ)
    return [{"slot": slot, "base": a["base"] / 4, "ad_ratio": a["ad_ratio"] / 4,
             "ap_ratio": a["ap_ratio"] / 4, "bonus_ad_ratio": 0.0,
             "cooldown": a["cd"], "damage_type": ""} for slot in ("Q", "W", "E", "R")]


def _is_magic(dtype: str) -> bool:
    return "MAGIC" in (dtype or "")


def ability_base(champ: D.Champion, level: int) -> float:
    """等级带来的技能基础伤害补正（技能表是满级数值，按等级线性折算到 60%~100%）。"""
    return 0.6 + 0.4 * (min(18, max(1, level)) - 1) / 17.0


# ---------------------------------------------------------------- 伤害计算


def mitigation(resist: float) -> float:
    r = max(0.0, resist)
    return r / (100.0 + r)


def eff_resist(resist: float, pen_pct: float) -> float:
    return max(0.0, resist * (1.0 - max(0.0, min(0.9, pen_pct))))


def damage_profile(att: Totals, champ: D.Champion, level: int,
                   target: Totals) -> dict:
    """对某个目标的每秒输出拆分。返回 phys/magic/true/total 以及技能占比。"""
    aa_share = archetype(champ)["aa_share"]
    crit_mult = 1.0 + att.crit * BASE_CRIT_MULT
    phys_aa = att.ad * att.atk_speed * crit_mult * (1.0 - mitigation(eff_resist(target.armor, att.armor_pen)))
    # 攻击特效（破败类）：按目标最大生命值比例
    onhit = att.onhit_ratio * max(0.0, target.hp) * att.atk_speed * 0.5
    onhit *= (1.0 - mitigation(eff_resist(target.armor, att.armor_pen)))

    lvl_scale = ability_base(champ, level)
    mag = phy = tru = 0.0
    for ab in abilities(champ):
        dmg = (ab["base"] * lvl_scale
               + ab["ad_ratio"] * att.ad
               + ab.get("bonus_ad_ratio", 0.0) * att.flat_ad
               + ab["ap_ratio"] * att.ap)
        cd = ab["cooldown"] / (1.0 + att.ah / 100.0)
        dps = dmg / max(0.5, cd) * 0.75          # 0.75：不是卡 CD 完美释放
        if ab["damage_type"] and _is_magic(ab["damage_type"]):
            mag += dps * (1.0 - mitigation(eff_resist(target.mr, att.magic_pen)))
        elif "TRUE" in (ab["damage_type"] or ""):
            tru += dps
        else:
            phy += dps * (1.0 - mitigation(eff_resist(target.armor, att.armor_pen)))
    # 咒刃类：每 1.5 秒一次强化普攻（基础AD + AP 分开算，避免给物理英雄虚高的法系收益）
    if att.spellblade_ad or att.spellblade_ap:
        base_ad = champ.ad + champ.ad_lvl * (max(1, min(18, level)) - 1)
        sb = (att.spellblade_ad * base_ad + att.spellblade_ap * att.ap) / 1.5
        phy += sb * (1.0 - mitigation(eff_resist(target.armor, att.armor_pen)))
    total = phys_aa * aa_share + mag + phy + tru + onhit * (1 - aa_share * 0.5)
    ability_part = mag + phy + tru
    return {
        "phys": phys_aa * aa_share + phy, "magic": mag, "true": tru,
        "onhit": onhit, "total": max(1.0, total),
        "ability_share": ability_part / max(1.0, total),
    }


def effective_hp(t: Totals, phys_share: float, magic_share: float,
                 pen_armor: float = 0.0, pen_mr: float = 0.0) -> float:
    """面对给定伤害构成时的等效血量。"""
    ps = max(0.0, min(1.0, phys_share))
    ms = max(0.0, min(1.0, magic_share))
    ts = max(0.0, 1.0 - ps - ms)
    taken = (ps * (1.0 - mitigation(eff_resist(t.armor, pen_armor)))
             + ms * (1.0 - mitigation(eff_resist(t.mr, pen_mr)))
             + ts)
    return max(1.0, t.hp) / max(0.05, taken)


# ---------------------------------------------------------------- 敌人画像


@dataclass
class Enemy:
    champ: D.Champion
    level: int
    items: list[D.Item]
    augments: list[str]

    def totals(self, weights: dict[str, float] | None = None) -> Totals:
        t = totals(self.champ, self.level, self.items, weights)
        mods = synergy.enemy_mods(self.augments)
        t.hp = t.hp * mods["hp"] + mods["hp_flat"]
        t.armor *= mods["resist"]
        t.mr *= mods["resist"]
        return t

    def dps_vs(self, mine: Totals) -> dict:
        t = self.totals()
        mods = synergy.enemy_mods(self.augments)
        prof = damage_profile(t, self.champ, self.level, mine)
        for k in ("phys", "magic", "true", "onhit", "total"):
            prof[k] *= mods["dmg"]
        return prof

    def healing_score(self) -> float:
        s = sum(i.lifesteal for i in self.items) * 2.0
        s += 1.0 if any(i.omnivamp for i in self.items) else 0.0
        s += 0.6 * sum(1 for a in self.augments if "治疗" in a or "吸血" in a or "渴血" in a or "会心" in a)
        return s

    def shield_score(self) -> float:
        return 0.5 * sum(1 for i in self.items if "护盾" in i.desc) + \
            0.8 * sum(1 for a in self.augments if "护盾" in a or "屏障" in a)


# ---------------------------------------------------------------- 推荐


@dataclass
class Suggestion:
    item: D.Item
    score: float
    ttk_gain: float
    ehp_gain: float
    dps_gain: float
    utility: float
    counter: float
    stat_delta: float
    stat_n: int
    reasons: list[str]


# 英雄能吃多少 AD/AP：用来惩罚「主属性完全用不上」的装备
STAT_AFFINITY = {
    "Mage": (0.15, 1.0), "Marksman": (1.0, 0.10), "Assassin": (1.0, 0.35),
    "Fighter": (1.0, 0.30), "Tank": (0.55, 0.30), "Support": (0.30, 0.75),
}


def stat_efficiency(champ: D.Champion, item: D.Item) -> float:
    """返回 0~1：这件装备的 AD/AP 有多少比例是英雄真能吃到的。"""
    ad_aff, ap_aff = STAT_AFFINITY.get(archetype(champ)["name"], (0.8, 0.5))
    total = item.ad + item.ap
    if total <= 0:
        return 1.0
    used = item.ad * ad_aff + item.ap * ap_aff
    return max(0.0, min(1.0, used / total))


def reference_enemies(level: int) -> list["Enemy"]:
    """没登记对面时的参照体：一个战士 + 一个法师，避免只按血量给坦克装打分。"""
    out = []
    for name in ("德玛西亚之力", "光辉女郎"):
        c = D.find_champion(name)
        if c:
            out.append(Enemy(champ=c, level=level, items=[], augments=[]))
    return out


def _blend(profile: dict) -> tuple[float, float]:
    """把输出构成折成物理/魔法占比。"""
    total = max(1.0, profile["total"])
    phys = (profile["phys"] + profile["onhit"]) / total
    magic = profile["magic"] / total
    s = max(1e-6, phys + magic)
    return phys / s, magic / s


def recommend(mine: Totals, champ: D.Champion, level: int,
              enemies: list[Enemy], my_items: list[D.Item],
              candidates: list[D.Item] | None = None,
              my_augments: list[str] | None = None,
              top_n: int = 5,
              prior: P.Prior | None = None) -> list[Suggestion]:
    weights = synergy.my_weights(my_augments or [])
    if not enemies:
        enemies = reference_enemies(level)
    cand = candidates if candidates is not None else list(D.legendary_items())
    owned = {i.id for i in my_items}

    # 敌方威胁与当前基线
    threats = []
    for e in enemies:
        prof = e.dps_vs(mine)
        threats.append((e, prof))
    threat_total = sum(p["total"] for _, p in threats) or 1.0

    base_ttk = 0.0
    for e, prof in threats:
        w = prof["total"] / threat_total
        ehp = effective_hp(e.totals(), *_blend(prof))
        base_ttk += w * ehp / max(1.0, damage_profile(mine, champ, level, e.totals())["total"])
    phys_in, magic_in = 0.0, 0.0
    for _, prof in threats:
        p, m = _blend(prof)
        phys_in += p * prof["total"]
        magic_in += m * prof["total"]
    mix = (phys_in + magic_in) or 1.0
    base_ehp = effective_hp(mine, phys_in / mix, magic_in / mix)

    avg_armor = sum(e.totals().armor for e, _ in threats) / max(1, len(threats))
    avg_mr = sum(e.totals().mr for e, _ in threats) / max(1, len(threats))
    avg_hp = sum(e.totals().hp for e, _ in threats) / max(1, len(threats))
    heal = sum(e.healing_score() for e, _ in threats)
    shields = sum(e.shield_score() for e, _ in threats)
    burst_threat = sum(1 for e, _ in threats if archetype(e.champ)["name"] in ("Assassin", "Mage"))

    out: list[Suggestion] = []
    for it in cand:
        if it.id in owned:
            continue
        t2 = totals(champ, level, my_items + [it], weights)
        dps_new = 0.0
        ttk_new = 0.0
        for e, prof in threats:
            w = prof["total"] / threat_total
            d = damage_profile(t2, champ, level, e.totals())["total"]
            dps_new += w * d
            ehp_e = effective_hp(e.totals(), *_blend(prof))
            ttk_new += w * ehp_e / max(1.0, d)
        ehp_new = effective_hp(t2, phys_in / mix, magic_in / mix)
        dps_old = sum((prof["total"] / threat_total) * damage_profile(mine, champ, level, e.totals())["total"]
                      for e, prof in threats)
        dps_gain = (dps_new - dps_old) / max(1.0, dps_old)
        ttk_gain = (base_ttk - ttk_new) / max(0.01, base_ttk)
        ehp_gain = (ehp_new - base_ehp) / max(1.0, base_ehp)

        # 功能性：急速/法力/治疗强度/移速
        util = 0.0
        util += min(0.6, (it.ah * weights.get("ah", 1.0)) / 100.0 * 0.5)
        util += 0.25 if it.mana and champ.mp > 0 else 0.0
        util += 0.2 if it.heal_shield_power else 0.0
        util += 0.1 if it.ms or it.ms_pct else 0.0

        reasons: list[str] = []
        counter = 0.0
        if it.grievous and heal >= 1.0:
            counter += 0.14
            reasons.append(f"对面续航总量 {heal:.1f}，重伤直接砍治疗")
        if it.shieldbreak and shields >= 1.0:
            counter += 0.10
            reasons.append("对面护盾来源多，破盾收益高")
        if it.armor_pen_pct and avg_armor >= 90:
            counter += 0.10
            reasons.append(f"对面平均护甲 {avg_armor:.0f}，百分比穿透收益高")
        if it.magic_pen_pct and avg_mr >= 90:
            counter += 0.09
            reasons.append(f"对面平均魔抗 {avg_mr:.0f}，法穿收益高")
        if avg_hp >= 2400 and (it.onhit or "百分比" in it.desc):
            counter += 0.08
            reasons.append(f"对面平均血量 {avg_hp:.0f}，百分比伤害吃香")
        if burst_threat >= 2 and (it.hp or it.armor or it.mr):
            counter += 0.06
            reasons.append("对面爆发点多，防御件能少死一次")
        if it.spellblade and mine.spellblade_ad <= 0 and archetype(champ)["name"] in ("Mage", "Fighter", "Assassin"):
            counter += 0.03
            reasons.append("咒刃配合技能连招")

        score = 0.45 * ttk_gain + 0.25 * ehp_gain + 0.20 * dps_gain + 0.10 * util + counter

        # 统计先验：aramhex-data 里「该英雄 + 我的海克斯」下这件装备的胜率差
        stat_delta, stat_n = 0.0, 0
        if prior is not None:
            stat_delta, conf, stat_n = prior.item_delta(champ.id, my_augments or [], it.id)
            if stat_n:
                score += max(-0.12, min(0.12, 0.02 * stat_delta * conf))
                if abs(stat_delta) >= 0.5:
                    reasons.append(f"统计 {stat_n} 局：该英雄+海克斯时此件 {stat_delta:+.1f}%")

        eff = stat_efficiency(champ, it)
        if eff < 0.8:
            score -= 0.15 * (1.0 - eff)
            if eff < 0.6:
                reasons.append(f"主属性利用率低（{eff * 100:.0f}%），慎买")
        if dps_gain > 0.05 and not reasons:
            reasons.append(f"输出提升 {dps_gain * 100:.1f}%")
        if ehp_gain > 0.05 and len(reasons) < 3:
            reasons.append(f"等效血量提升 {ehp_gain * 100:.1f}%")
        out.append(Suggestion(it, score, ttk_gain, ehp_gain, dps_gain, util, counter,
                              stat_delta, stat_n, reasons[:5]))

    out.sort(key=lambda s: -s.score)
    return out[:top_n]
