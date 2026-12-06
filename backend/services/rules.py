# -*- coding: utf-8 -*-
"""钟表游丝校准台 · 行业规则册（功能题切口预留）。"""
from __future__ import annotations
from typing import Any

CHAIN = '机芯入台 → 游丝选配 → 摆轮装校 → 等时性测 → 位差测 → 温度补偿 → 走时走字 → 出厂检定签'
FORBID = '切向/粗磨/克拉/品位证/回测批/风控尺'
PRODUCT = 'cc-watchhair-lab'

def rule_movements_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """机芯入台入口规则：状态与邻工序对照。"""
    row = row or {}
    status = str(row.get("status") or '草稿')
    return {
        "step": 1,
        "slug": 'movements',
        "title": '机芯入台',
        "table": 'movement_in',
        "status": status,
        "default_status": '草稿',
        "hint": f"{title}当前态={{status}}；主链={{CHAIN}}",
    }

def rule_movements_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """机芯入台阻断文案（基线占位，出题时钉死真门闩）。"""
    info = rule_movements_entry(row)
    out = []
    if info["status"] in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配"}:
        out.append("机芯入台仍为试/草稿档，下游正式写口应拒")
    if info["status"] in {"失败"}:
        out.append("机芯入台失败档禁止签发类写口")
    return out

def rule_hairs_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """游丝选配入口规则：状态与邻工序对照。"""
    row = row or {}
    status = str(row.get("status") or '试配')
    return {
        "step": 2,
        "slug": 'hairs',
        "title": '游丝选配',
        "table": 'hairspring_pick',
        "status": status,
        "default_status": '试配',
        "hint": f"{title}当前态={{status}}；主链={{CHAIN}}",
    }

def rule_hairs_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """游丝选配阻断文案（基线占位，出题时钉死真门闩）。"""
    info = rule_hairs_entry(row)
    out = []
    if info["status"] in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配"}:
        out.append("游丝选配仍为试/草稿档，下游正式写口应拒")
    if info["status"] in {"失败"}:
        out.append("游丝选配失败档禁止签发类写口")
    return out

def rule_balances_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """摆轮装校入口规则：状态与邻工序对照。"""
    row = row or {}
    status = str(row.get("status") or '待校')
    return {
        "step": 3,
        "slug": 'balances',
        "title": '摆轮装校',
        "table": 'balance_fit',
        "status": status,
        "default_status": '待校',
        "hint": f"{title}当前态={{status}}；主链={{CHAIN}}",
    }

def rule_balances_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """摆轮装校阻断文案（基线占位，出题时钉死真门闩）。"""
    info = rule_balances_entry(row)
    out = []
    if info["status"] in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配"}:
        out.append("摆轮装校仍为试/草稿档，下游正式写口应拒")
    if info["status"] in {"失败"}:
        out.append("摆轮装校失败档禁止签发类写口")
    return out

def rule_isochrons_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """等时性测入口规则：状态与邻工序对照。"""
    row = row or {}
    status = str(row.get("status") or '未测')
    return {
        "step": 4,
        "slug": 'isochrons',
        "title": '等时性测',
        "table": 'isochron_test',
        "status": status,
        "default_status": '未测',
        "hint": f"{title}当前态={{status}}；主链={{CHAIN}}",
    }

def rule_isochrons_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """等时性测阻断文案（基线占位，出题时钉死真门闩）。"""
    info = rule_isochrons_entry(row)
    out = []
    if info["status"] in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配"}:
        out.append("等时性测仍为试/草稿档，下游正式写口应拒")
    if info["status"] in {"失败"}:
        out.append("等时性测失败档禁止签发类写口")
    return out

def rule_positions_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """位差测入口规则：状态与邻工序对照。"""
    row = row or {}
    status = str(row.get("status") or '未稳')
    return {
        "step": 5,
        "slug": 'positions',
        "title": '位差测',
        "table": 'position_test',
        "status": status,
        "default_status": '未稳',
        "hint": f"{title}当前态={{status}}；主链={{CHAIN}}",
    }

def rule_positions_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """位差测阻断文案（基线占位，出题时钉死真门闩）。"""
    info = rule_positions_entry(row)
    out = []
    if info["status"] in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配"}:
        out.append("位差测仍为试/草稿档，下游正式写口应拒")
    if info["status"] in {"失败"}:
        out.append("位差测失败档禁止签发类写口")
    return out

def rule_temps_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """温度补偿入口规则：状态与邻工序对照。"""
    row = row or {}
    status = str(row.get("status") or '未齐')
    return {
        "step": 6,
        "slug": 'temps',
        "title": '温度补偿',
        "table": 'temp_comp',
        "status": status,
        "default_status": '未齐',
        "hint": f"{title}当前态={{status}}；主链={{CHAIN}}",
    }

def rule_temps_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """温度补偿阻断文案（基线占位，出题时钉死真门闩）。"""
    info = rule_temps_entry(row)
    out = []
    if info["status"] in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配"}:
        out.append("温度补偿仍为试/草稿档，下游正式写口应拒")
    if info["status"] in {"失败"}:
        out.append("温度补偿失败档禁止签发类写口")
    return out

def rule_rates_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """走时走字入口规则：状态与邻工序对照。"""
    row = row or {}
    status = str(row.get("status") or '待走')
    return {
        "step": 7,
        "slug": 'rates',
        "title": '走时走字',
        "table": 'rate_run',
        "status": status,
        "default_status": '待走',
        "hint": f"{title}当前态={{status}}；主链={{CHAIN}}",
    }

def rule_rates_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """走时走字阻断文案（基线占位，出题时钉死真门闩）。"""
    info = rule_rates_entry(row)
    out = []
    if info["status"] in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配"}:
        out.append("走时走字仍为试/草稿档，下游正式写口应拒")
    if info["status"] in {"失败"}:
        out.append("走时走字失败档禁止签发类写口")
    return out

def rule_certs_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """出厂检定签入口规则：状态与邻工序对照。"""
    row = row or {}
    status = str(row.get("status") or '草稿')
    return {
        "step": 8,
        "slug": 'certs',
        "title": '出厂检定签',
        "table": 'final_cert',
        "status": status,
        "default_status": '草稿',
        "hint": f"{title}当前态={{status}}；主链={{CHAIN}}",
    }

def rule_certs_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """出厂检定签阻断文案（基线占位，出题时钉死真门闩）。"""
    info = rule_certs_entry(row)
    out = []
    if info["status"] in {"草稿", "试焙", "试煮", "试凝", "试拆", "试配"}:
        out.append("出厂检定签仍为试/草稿档，下游正式写口应拒")
    if info["status"] in {"失败"}:
        out.append("出厂检定签失败档禁止签发类写口")
    return out

def all_rule_entries() -> list[dict[str, Any]]:
    return [
        rule_movements_entry(),
        rule_hairs_entry(),
        rule_balances_entry(),
        rule_isochrons_entry(),
        rule_positions_entry(),
        rule_temps_entry(),
        rule_rates_entry(),
        rule_certs_entry(),
    ]

def rules_bundle() -> dict[str, Any]:
    return {
        "product": PRODUCT,
        "chain": CHAIN,
        "forbid": FORBID,
        "entries": all_rule_entries(),
    }

