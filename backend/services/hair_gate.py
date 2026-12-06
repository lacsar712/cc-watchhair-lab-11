# -*- coding: utf-8 -*-
"""联读门闩 · 钟表游丝校准台。"""
from __future__ import annotations
from typing import Any
from db import connect


def snapshot(ref: str = "") -> dict[str, Any]:
    with connect() as conn:
        packs = {
        "movements": conn.execute("SELECT * FROM movement_in ORDER BY id DESC LIMIT 8").fetchall(),
        "hairs": conn.execute("SELECT * FROM hairspring_pick ORDER BY id DESC LIMIT 8").fetchall(),
        "balances": conn.execute("SELECT * FROM balance_fit ORDER BY id DESC LIMIT 8").fetchall(),
        "isochrons": conn.execute("SELECT * FROM isochron_test ORDER BY id DESC LIMIT 8").fetchall(),
        "positions": conn.execute("SELECT * FROM position_test ORDER BY id DESC LIMIT 8").fetchall(),
        "temps": conn.execute("SELECT * FROM temp_comp ORDER BY id DESC LIMIT 8").fetchall(),
        "rates": conn.execute("SELECT * FROM rate_run ORDER BY id DESC LIMIT 8").fetchall(),
        "certs": conn.execute("SELECT * FROM final_cert ORDER BY id DESC LIMIT 8").fetchall(),
        }
    out = {k: [dict(r) for r in rows] for k, rows in packs.items()}
    checks = []
    for k, rows in out.items():
        ok = bool(rows)
        checks.append({
            "title": k,
            "ok": ok,
            "detail": ("已有记录" if ok else "尚无记录") + (f" · 引用={ref}" if ref else ""),
        })
    from services.rules import rules_bundle
    return {
        "ref": ref,
        "pages": out,
        "rules": rules_bundle(),
        "readiness": {
            "summary_zh": "联读齐套概览（基线占位，功能题再钉门闩）",
            "checks": checks,
        },
    }


def triage() -> dict[str, Any]:
    items = []
    snap = snapshot()
    for c in snap["readiness"]["checks"]:
        if not c["ok"]:
            items.append({"kind": "缺册", "ref": c["title"], "text": c["detail"]})
    from services.rules import all_rule_entries
    for e in all_rule_entries():
        if e.get("status") in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配", "失败"}:
            items.append({"kind": "规则提示", "ref": e["slug"], "text": e["hint"]})
    return {"count": len(items), "items": items}


def board() -> dict[str, Any]:
    t = triage()
    from services.rules import rules_bundle
    return {"title": '钟表游丝校准台', "triage": t, "chain": '机芯入台 → 游丝选配 → 摆轮装校 → 等时性测 → 位差测 → 温度补偿 → 走时走字 → 出厂检定签', "rules": rules_bundle()}
