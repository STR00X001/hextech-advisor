"""离线批处理：用 DeepSeek 把装备/海克斯描述抽成结构化 JSON。

    set DEEPSEEK_API_KEY=sk-...
    python tools/extract_effects.py --kind items --limit 20
    python tools/extract_effects.py --kind augments --limit 20

结果追加到 data/effects.json（按 kind:id 去重），已有条目默认跳过，--force 覆盖。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from advisor import data as D, llm  # noqa: E402

OUT = ROOT / "data" / "effects.json"


def load() -> dict:
    try:
        return json.loads(OUT.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save(d: dict) -> None:
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", choices=["items", "augments"], default="items")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    if not llm.available():
        raise SystemExit("没有 DEEPSEEK_API_KEY")
    store = load()
    n = 0
    if args.kind == "items":
        rows = [(str(i.id), i.name, i.desc) for i in D.items()]
    else:
        rows = [(a["name_zh"] or a["name_en"], a["name_zh"] or a["name_en"],
                 a.get("effect_zh") or "") for a in D.augments()]
    for key, name, desc in rows:
        k = f"{args.kind}:{key}"
        if k in store and not args.force:
            continue
        try:
            eff = llm.extract_effect(args.kind, name, desc)
            store[k] = {"name": name, "desc": desc[:200], "effect": eff}
            save(store)
            n += 1
            print(f"ok {k} {name}")
        except Exception as exc:
            print(f"skip {k} {name}: {type(exc).__name__} {str(exc)[:80]}")
        if n >= args.limit:
            break
    print(f"done; total {len(store)} entries -> {OUT}")


if __name__ == "__main__":
    main()
