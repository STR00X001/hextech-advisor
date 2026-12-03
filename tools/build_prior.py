"""把 aramhex-data（CC BY-NC 4.0）的统计压成本程序用的先验表。

数据来源：https://github.com/czgreat/aramhex-data
统计口径：该仓库 patches/16.23/normal 下的全体样本；每条装备行都带 baseline，
我们只保留「相对 baseline 的百分点差」和样本量，避免把不同分母混在一起。

输出 data/prior.json：
{
  "patch": "16.23",
  "augment_ids": {"秘术冲拳": "1068", ...},
  "hero_augment_items": {"17": {"1068": {"3031": {"n":1234,"w":640,"bn":56789,"bw":28000}}}},
  "hero_items": {"17": {"3031": {"n":9999,"w":5100}}}
}
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw_aramhex"
OUT = ROOT / "data" / "prior.json"


def main() -> None:
    aug_meta = json.loads((RAW / "augments.json").read_text(encoding="utf-8"))
    hai = json.loads((RAW / "hero_augment_items.json").read_text(encoding="utf-8"))
    hrec = json.loads((RAW / "hero_item_recommendations.json").read_text(encoding="utf-8"))

    augment_ids = {}
    for aid, meta in aug_meta.items():
        name = (meta or {}).get("name")
        if name:
            augment_ids[name] = aid

    hero_augment_items = {}
    for hid, per_aug in hai.items():
        if not isinstance(per_aug, dict):
            continue
        out_h = {}
        for aid, cfg in per_aug.items():
            if not isinstance(cfg, dict):
                continue
            base = cfg.get("baseline") or {}
            bn, bw = int(base.get("games") or 0), int(base.get("wins") or 0)
            rows = {}
            for it in cfg.get("items") or []:
                iid = str(it.get("item") or "")
                if not iid:
                    continue
                n, w = int(it.get("games") or 0), int(it.get("wins") or 0)
                if n <= 0:
                    continue
                rows[iid] = {"n": n, "w": w, "bn": bn, "bw": bw}
            if rows:
                out_h[aid] = rows
        if out_h:
            hero_augment_items[hid] = out_h

    hero_items = {}
    for hid, rows in hrec.items():
        if not isinstance(rows, dict):
            continue
        out = {}
        for iid, st in rows.items():
            n, w = int((st or {}).get("games") or 0), int((st or {}).get("wins") or 0)
            if n > 0:
                out[str(iid)] = {"n": n, "w": w}
        if out:
            hero_items[hid] = out

    # 当前模式在用的装备名单：统计里出现过的 id → 名字，用来过滤掉老版本残留装备
    raw_items = {str(i.get("id")): (i.get("name") or "") for i in
                 json.loads((ROOT / "data" / "raw" / "items_raw.json").read_text(encoding="utf-8"))}
    used_ids = set()
    for per_aug in hero_augment_items.values():
        for rows in per_aug.values():
            used_ids.update(rows)
    for rows in hero_items.values():
        used_ids.update(rows)
    whitelist = sorted({raw_items[i] for i in used_ids if raw_items.get(i)})

    payload = {
        "item_whitelist": whitelist,
        "patch": "16.23",
        "source": "https://github.com/czgreat/aramhex-data (CC BY-NC 4.0)",
        "augment_ids": augment_ids,
        "hero_augment_items": hero_augment_items,
        "hero_items": hero_items,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"augment_ids={len(augment_ids)} heroes_with_aug_items={len(hero_augment_items)} "
          f"heroes_with_items={len(hero_items)} size={OUT.stat().st_size/1024:.0f}KB")


if __name__ == "__main__":
    main()
