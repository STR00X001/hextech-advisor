"""左上角「目标面板」的解析层。

LoL 里点选一个单位，左上角会显示它的实时面板（生命/攻击力/法强/护甲/魔抗/攻速…）。
这块面板比我们自己算的准：它包含海克斯、装备被动、增益的最终结果。
所以策略是——有面板就用面板，没面板退回模型估算。

本模块只做「把 OCR 出来的文字行变成结构化面板」，不绑定具体 OCR 引擎，
方便先用假数据测；接 RapidOCR 时把识别结果按 (text, y) 传进来即可。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .. import data as D

LABELS = {
    "攻击力": "ad", "法术强度": "ap", "护甲": "armor", "魔法抗性": "mr", "魔抗": "mr",
    "攻击速度": "atk_speed", "暴击几率": "crit", "暴击": "crit", "移动速度": "ms",
    "技能急速": "ah", "生命值": "hp", "最大生命值": "hp", "法力值": "mana",
    "穿甲": "lethality", "护甲穿透": "armor_pen", "法术穿透": "magic_pen",
}

STRUCTURE_WORDS = ("防御塔", "水晶", "基地", "兵营", "塔")
MINION_WORDS = ("小兵", "超级兵", "炮车", "近战", "远程兵", "攻城")
MONSTER_WORDS = ("野怪", "元素龙", "巨龙", "纳什", "峡谷先锋", "河蟹", "魔沼", "蜥蜴", "石甲虫", "锋喙鸟")
SUMMON_WORDS = ("守卫", "陷阱", "假眼", "宠物", "炮台", "分身", "图腾")

NUM = re.compile(r"(\d+(?:\.\d+)?)\s*%?")


@dataclass
class TargetPanel:
    name: str = ""
    kind: str = "unknown"          # champion / structure / minion / monster / summon / unknown
    ok: bool = False
    stats: dict[str, float] = field(default_factory=dict)
    raw: list[str] = field(default_factory=list)

    def as_measured(self) -> dict[str, float]:
        """给 winrate.PlayerView.measured 用：只保留能直接替换面板的字段。"""
        keep = {"ad", "ap", "hp", "armor", "mr", "atk_speed", "crit", "ah"}
        return {k: v for k, v in self.stats.items() if k in keep}


def classify(name: str) -> str:
    n = name or ""
    if any(w in n for w in STRUCTURE_WORDS):
        return "structure"
    if any(w in n for w in SUMMON_WORDS):
        return "summon"
    if any(w in n for w in MONSTER_WORDS):
        return "monster"
    if any(w in n for w in MINION_WORDS):
        return "minion"
    if D.find_champion(n):
        return "champion"
    return "unknown"


def _value_after_label(line: str, label: str) -> float | None:
    """从「攻击力 205」「205 攻击力」这两种排布里取数字。"""
    if label not in line:
        return None
    rest = line.split(label, 1)
    candidates = []
    for part in rest:
        for m in NUM.finditer(part):
            candidates.append(float(m.group(1)))
    if not candidates:
        return None
    # 取紧挨标签的那一侧：优先标签后面的第一个数字
    tail = [float(m.group(1)) for m in NUM.finditer(rest[1])] if len(rest) > 1 else []
    return tail[0] if tail else candidates[0]


def parse(lines: list[str] | list[tuple[str, float]]) -> TargetPanel:
    """lines 可以是纯文本行，也可以是 (text, y) —— y 用来判断谁是标题。"""
    texts: list[str] = []
    for item in lines:
        if isinstance(item, tuple):
            texts.append(str(item[0]))
        else:
            texts.append(str(item))
    texts = [t.strip() for t in texts if t and t.strip()]
    panel = TargetPanel(raw=texts)
    if not texts:
        return panel
    # 标题：最常见是短行、且能在英雄库或单位词表里命中
    name = ""
    for t in texts[:4]:
        if len(t) <= 8 and classify(t) != "unknown":
            name = t
            break
    if not name:
        name = texts[0][:12]
    panel.name = name
    panel.kind = classify(name)
    for line in texts:
        for label, key in LABELS.items():
            if label in line and key not in panel.stats:
                v = _value_after_label(line, label)
                if v is not None:
                    panel.stats[key] = v
    panel.ok = bool(panel.stats) and panel.kind == "champion"
    return panel


def is_my_enemy(panel: TargetPanel, enemies: list[str]) -> bool:
    """面板上的名字是不是我们登记过的对面英雄（防止点到塔/兵/召唤物时污染数据）。"""
    if panel.kind != "champion":
        return False
    for e in enemies:
        c = D.find_champion(e)
        if c and (c.short in panel.name or c.name in panel.name):
            return True
    return False
