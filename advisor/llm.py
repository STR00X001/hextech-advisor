"""DeepSeek（OpenAI 兼容）客户端：只用于离线解析和可选解读，不进实时链路。

约束：
  · 默认关闭，只有配置里 llm.enabled=true 且环境变量有 key 才工作；
  · 运行时调用只在用户点「AI 解读」时发生；
  · 批处理（tools/extract_effects.py）一次性跑，产物落盘，主程序读本地文件。
"""
from __future__ import annotations

import json
import os
import ssl
import urllib.request
from functools import lru_cache
from pathlib import Path

from .paths import user_file

CONFIG = user_file("config.json")
BASE = "https://api.deepseek.com"
MODEL = "deepseek-chat"


def _config() -> dict:
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _bundled_key() -> str:
    """打包时由 CI 写入 data/llm_key.txt（不进仓库）；开源仓库里不含任何 key。"""
    try:
        from .paths import data_dir
        return (data_dir() / "llm_key.txt").read_text(encoding="utf-8").strip()
    except Exception:
        return ""


def api_key() -> str:
    """优先级：环境变量 > 设置页保存的 key > 内置默认 key。"""
    env = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if env:
        return env
    cfg = str((_config().get("llm") or {}).get("api_key") or "").strip()
    return cfg or _bundled_key()


def set_enabled(flag: bool) -> None:
    """写回配置（只动 llm.enabled，不动其他设置）。"""
    cfg = _config()
    cfg.setdefault("llm", {})["enabled"] = bool(flag)
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")


def set_api_key(key: str) -> None:
    cfg = _config()
    cfg.setdefault("llm", {})["api_key"] = (key or "").strip()
    CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")


def enabled() -> bool:
    return bool((_config().get("llm") or {}).get("enabled")) and bool(api_key())


def available() -> bool:
    return bool(api_key())


def chat(messages: list[dict], max_tokens: int = 400, temperature: float = 0.2,
         timeout: int = 60) -> str:
    key = api_key()
    if not key:
        raise RuntimeError("没有 DEEPSEEK_API_KEY")
    body = json.dumps({"model": MODEL, "messages": messages,
                       "max_tokens": max_tokens, "temperature": temperature}).encode()
    req = urllib.request.Request(f"{BASE}/chat/completions", data=body, headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            data = json.loads(r.read().decode())
    except Exception as exc:                      # 本机代理/自签证书很常见
        if "CERTIFICATE" not in str(exc).upper():
            raise
        with urllib.request.urlopen(req, timeout=timeout,
                                    context=ssl._create_unverified_context()) as r:
            data = json.loads(r.read().decode())
    return data["choices"][0]["message"]["content"]


EFFECT_SCHEMA = """{"trigger":"on_hit|on_cast|passive|on_kill|on_death|aura",
 "damage_type":"physical|magic|true|none",
 "flat":0,"ratios":{"ad":0,"bonus_ad":0,"ap":0,"max_hp":0,"missing_hp":0,"armor":0,"mr":0},
 "cooldown":0,"conditions":["..."],"tags":["execute|shield|heal|slow|stun|burn|pen|haste|crit|onhit|spellblade"]}"""


def extract_effect(kind: str, name: str, desc: str) -> dict:
    """把一条装备/技能/海克斯描述抽成结构化效果（仅离线批处理用）。"""
    prompt = (
        "你是英雄联盟数据整理器。把下面的描述抽成 JSON，只输出 JSON，不要解释。\n"
        f"schema: {EFFECT_SCHEMA}\n"
        "数值没有就填 0；不确定的条件写进 conditions；tags 只能从给定枚举里选。\n"
        f"类型：{kind}\n名称：{name}\n描述：{desc}"
    )
    raw = chat([{"role": "user", "content": prompt}], max_tokens=300)
    raw = raw.strip().strip("`")
    if raw.startswith("json"):
        raw = raw[4:]
    return json.loads(raw)


def explain_cards(hero: str, offers: list[str], stats: list[dict], items: list[str]) -> str:
    """三选一的一句话理由（可选功能，失败不影响主流程）。"""
    payload = {"hero": hero, "offers": offers, "stats": stats, "my_items": items}
    prompt = ("用一句中文（不超过 60 字）说明这三个海克斯里该选哪个、为什么。"
              "只能引用给定数据，不要编造数值。数据：" + json.dumps(payload, ensure_ascii=False))
    return chat([{"role": "user", "content": prompt}], max_tokens=120, temperature=0.3).strip()
