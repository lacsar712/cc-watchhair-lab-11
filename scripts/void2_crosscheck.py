#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""watchhair-11 · 复核原因凭证跨表双写联查核对账实脚本。

直连 watchhair.sqlite3（只读 URI），把作废切口涉及的七张表做联合账实核对：
  final_cert                签章席签态（status/seal_state/void_state）
  cert_void                 正式作废主账（一签一账，UNIQUE(cert_id)）
  cert_void_review          双人复核边（两人、不同、链回 void_id）
  cert_void_reason          作废原因码凭证（码非空、链回 void_id）
  walk_quota_lock           走字名额锁（locked→returned 且链回 void_id）
  void_intent_ledger        乙案切流账册（pending/archived/promoted）
  void_archive              残作废只读归档

核对规则（与 backend/services/void_svc.reconcile 同一 oracle，独立 SQL 复算）：
  R1 每笔正式作废：签态必须 已作废/熄/已作废；
  R2 每笔正式作废：复核边存在、两复核人非空且不同、void_id 链回本账；
  R3 每笔正式作废：原因凭证存在、reason_code 非空、void_id 链回本账；
  R4 每笔正式作废：名额锁存在且 state=returned、void_id 链回本账；
  R5 脏态扫描：签呈作废态（已作废/熄/已作废）却无正式主账 → 半修脏数据；
  R6 残作废守卫：archived 意图的旁路凭证 void_id 必须为空，且对应名额锁仍 locked
     （rates 绝不能把残作废当成名额已退回）；pending 冻结期签必须仍亮、额仍锁；
  R7 计数账实：returned 锁数 == 正式作废数；UNIQUE(cert_id) 无重复主账。

纯标准库；用法：
  python3 scripts/void2_crosscheck.py --db /dev/shm/wh-void2-live/watchhair.sqlite3
  python3 scripts/void2_crosscheck.py            # 取 $WATCHHAIR_DATA/watchhair.sqlite3 或 /data/...
退出码 0 = 账实全部对平。
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path


def connect_ro(db_path: Path) -> sqlite3.Connection:
    if not db_path.is_file():
        raise SystemExit(f"[FATAL] 数据库不存在: {db_path}（可用 --db 指定，或先启动服务造数）")
    uri = f"file:{db_path.resolve()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=8000")
    return conn


def table_exists(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def main() -> int:
    ap = argparse.ArgumentParser()
    default_db = os.environ.get("WATCHHAIR_DATA") and str(Path(os.environ["WATCHHAIR_DATA"]) / "watchhair.sqlite3") \
        or "/data/watchhair.sqlite3"
    ap.add_argument("--db", default=default_db, help="watchhair.sqlite3 路径")
    args = ap.parse_args()
    db_path = Path(args.db)

    print("=" * 72)
    print(f"watchhair-11 跨表双写联查 · db={db_path}")
    print("=" * 72)
    conn = connect_ro(db_path)
    required = ["final_cert", "cert_void", "cert_void_review", "cert_void_reason",
                "walk_quota_lock", "void_intent_ledger", "void_archive"]
    missing_tables = [t for t in required if not table_exists(conn, t)]
    if missing_tables:
        print(f"[FATAL] 缺少 void2 表: {missing_tables}；请先用新版后端 ensure_db 建表")
        return 2

    mismatches: list[str] = []
    notes: list[str] = []

    def bad(rule: str, msg: str):
        mismatches.append(f"[{rule}] {msg}")
        print(f"  [MISMATCH] [{rule}] {msg}")

    def ok(rule: str, msg: str):
        print(f"  [OK] [{rule}] {msg}")

    # ---- 计数总览 ----
    def count(sql: str, params=()):
        return int(conn.execute(sql, params).fetchone()[0])

    n_cert = count("SELECT COUNT(*) FROM final_cert")
    n_void = count("SELECT COUNT(*) FROM cert_void")
    n_review_linked = count("SELECT COUNT(*) FROM cert_void_review WHERE void_id IS NOT NULL")
    n_review_bypass = count("SELECT COUNT(*) FROM cert_void_review WHERE void_id IS NULL")
    n_reason_linked = count("SELECT COUNT(*) FROM cert_void_reason WHERE void_id IS NOT NULL")
    n_reason_bypass = count("SELECT COUNT(*) FROM cert_void_reason WHERE void_id IS NULL")
    q_locked = count("SELECT COUNT(*) FROM walk_quota_lock WHERE state='locked'")
    q_returned = count("SELECT COUNT(*) FROM walk_quota_lock WHERE state='returned'")
    intent_states = {r["state"]: r["c"] for r in conn.execute(
        "SELECT state, COUNT(*) AS c FROM void_intent_ledger GROUP BY state")}
    n_archive = count("SELECT COUNT(*) FROM void_archive")
    dup_void_cert = count("SELECT COUNT(*) FROM (SELECT cert_id FROM cert_void GROUP BY cert_id HAVING COUNT(*)>1)")

    print("\n-- 账册计数 --")
    overview = [
        ("final_cert 检定签", n_cert), ("cert_void 正式作废主账", n_void),
        ("复核边(已链正式账)", n_review_linked), ("复核边(旁路 intent_no)", n_review_bypass),
        ("原因凭证(已链正式账)", n_reason_linked), ("原因凭证(旁路 intent_no)", n_reason_bypass),
        ("名额锁 locked", q_locked), ("名额锁 returned", q_returned),
        ("意图 pending", intent_states.get("pending", 0)),
        ("意图 archived", intent_states.get("archived", 0)),
        ("意图 promoted", intent_states.get("promoted", 0)),
        ("void_archive 残归档", n_archive),
        ("重复 cert_id 作废主账组", dup_void_cert),
    ]
    width = max(len(name) for name, _ in overview)
    for name, n in overview:
        print(f"  {name.ljust(width)}  {n}")

    # ---- R7 唯一性/计数账实 ----
    print("\n-- R7 主账唯一性与名额计数 --")
    if dup_void_cert == 0:
        ok("R7", "cert_void.cert_id 无重复（一签一作废主账）")
    else:
        bad("R7", f"存在 {dup_void_cert} 组 cert_id 重复正式作废主账（并发覆盖？）")
    if q_returned == n_void:
        ok("R7", f"returned 名额锁 {q_returned} == 正式作废 {n_void}")
    else:
        bad("R7", f"returned 名额锁 {q_returned} != 正式作废主账 {n_void}（名额账实不符）")

    # ---- R1~R4 逐笔正式作废五对五 ----
    print("\n-- R1~R4 逐笔正式作废联查 --")
    voids = conn.execute("SELECT * FROM cert_void ORDER BY id").fetchall()
    for v in voids:
        vid, cid = v["id"], v["cert_id"]
        tag = f"void#{vid} {v['void_no']} cert#{cid} {v['cert_no']} mode={v['mode']}"
        cert = conn.execute("SELECT * FROM final_cert WHERE id=?", (cid,)).fetchone()
        if cert is None:
            bad("R1", f"{tag}: final_cert 记录缺失")
        elif cert["status"] == "已作废" and cert["seal_state"] == "熄" and cert["void_state"] == "已作废":
            ok("R1", f"{tag}: 签态 已作废/熄/已作废")
        else:
            bad("R1", f"{tag}: 签态不符 status={cert['status']} seal={cert['seal_state']} void_state={cert['void_state']}（只熄签章徽的半修？）")

        rv = conn.execute("SELECT * FROM cert_void_review WHERE id=?", (v["review_id"],)).fetchone()
        if rv is None:
            bad("R2", f"{tag}: review_id={v['review_id']} 复核边缺失")
        elif not rv["reviewer_a"] or not rv["reviewer_b"] or rv["reviewer_a"] == rv["reviewer_b"]:
            bad("R2", f"{tag}: 双人复核边不齐/同一人 a={rv['reviewer_a']!r} b={rv['reviewer_b']!r}")
        elif rv["void_id"] != vid:
            bad("R2", f"{tag}: 复核边 void_id={rv['void_id']} 未链回本账 {vid}")
        else:
            ok("R2", f"{tag}: 双人复核边 {rv['reviewer_a']}/{rv['reviewer_b']} 已链回")

        rs = conn.execute("SELECT * FROM cert_void_reason WHERE id=?", (v["reason_voucher_id"],)).fetchone()
        if rs is None:
            bad("R3", f"{tag}: reason_voucher_id={v['reason_voucher_id']} 原因凭证缺失")
        elif not rs["reason_code"]:
            bad("R3", f"{tag}: 原因码为空")
        elif rs["void_id"] != vid:
            bad("R3", f"{tag}: 原因凭证 void_id={rs['void_id']} 未链回本账 {vid}")
        else:
            ok("R3", f"{tag}: 原因码 {rs['reason_code']} 凭证已链回")

        ql = conn.execute("SELECT * FROM walk_quota_lock WHERE cert_id=?", (cid,)).fetchone()
        if ql is None:
            bad("R4", f"{tag}: walk_quota_lock 缺失（签发未锁名额？）")
        elif ql["state"] != "returned" or ql["void_id"] != vid:
            bad("R4", f"{tag}: 名额锁 state={ql['state']} void_id={ql['void_id']}（应 returned 且链 {vid}）")
        else:
            ok("R4", f"{tag}: 走字名额已退回并链回（lock#{ql['id']}）")

    # ---- R5 脏态扫描（假绿/半修） ----
    print("\n-- R5 脏签扫描（签呈作废态但无主账） --")
    dirty = conn.execute(
        "SELECT id, cert_no, status, seal_state, void_state FROM final_cert "
        "WHERE COALESCE(status,'')='已作废' OR COALESCE(seal_state,'亮')='熄' "
        "OR COALESCE(void_state,'正常')='已作废'"
    ).fetchall()
    formal_cert_ids = {v["cert_id"] for v in voids}
    dirty_orphan = [c for c in dirty if c["id"] not in formal_cert_ids]
    if not dirty_orphan:
        ok("R5", f"扫描 {len(dirty)} 个作废态签，全部有正式主账")
    else:
        for c in dirty_orphan:
            bad("R5", f"cert#{c['id']} {c['cert_no']} status={c['status']} seal={c['seal_state']} "
                      f"void_state={c['void_state']} 已灭签但无 cert_void/复核边/原因码（三处假绿之签章席半修）")

    # ---- R6 残作废 / 冻结期守卫（beta 失败测：rates 不得把残作废当退回） ----
    print("\n-- R6 乙案残作废与冻结期守卫 --")
    archived = conn.execute("SELECT * FROM void_intent_ledger WHERE state='archived'").fetchall()
    for i in archived:
        cid = i["cert_id"]
        bypass_r = conn.execute(
            "SELECT COUNT(*) AS c FROM cert_void_review WHERE intent_no=? AND void_id IS NOT NULL",
            (i["intent_no"],)).fetchone()["c"]
        bypass_s = conn.execute(
            "SELECT COUNT(*) AS c FROM cert_void_reason WHERE intent_no=? AND void_id IS NOT NULL",
            (i["intent_no"],)).fetchone()["c"]
        ql = conn.execute("SELECT state, void_id FROM walk_quota_lock WHERE cert_id=?", (cid,)).fetchone()
        cert = conn.execute("SELECT seal_state, void_state, status FROM final_cert WHERE id=?", (cid,)).fetchone()
        problems = []
        if bypass_r or bypass_s:
            problems.append(f"旁路凭证被链到正式 void（review={bypass_r} reason={bypass_s}）")
        if ql is None or ql["state"] != "locked" or ql["void_id"] is not None:
            problems.append(f"残作废对应名额锁异常: {dict(ql) if ql else None}")
        if cert is None or cert["seal_state"] != "亮" or cert["void_state"] != "正常":
            problems.append(f"残作废正式签被改动: {dict(cert) if cert else None}")
        ar = conn.execute("SELECT archive_no FROM void_archive WHERE intent_no=?", (i["intent_no"],)).fetchone()
        if ar is None:
            problems.append("void_archive 无对应归档行")
        if problems:
            bad("R6", f"archived intent {i['intent_no']} cert#{cid}: " + "；".join(problems))
        else:
            ok("R6", f"残作废 {i['intent_no']} → 归档 {ar['archive_no']}，旁路凭证悬空、名额仍锁、签仍亮")

    pending = conn.execute("SELECT * FROM void_intent_ledger WHERE state='pending'").fetchall()
    for i in pending:
        cid = i["cert_id"]
        ql = conn.execute("SELECT state FROM walk_quota_lock WHERE cert_id=?", (cid,)).fetchone()
        cert = conn.execute("SELECT seal_state, void_state FROM final_cert WHERE id=?", (cid,)).fetchone()
        if cert and cert["void_state"] == "冻结待升正" and cert["seal_state"] == "亮" \
                and ql and ql["state"] == "locked":
            ok("R6", f"冻结意图 {i['intent_no']} cert#{cid}: 签亮/冻结待升正/名额仍锁")
        else:
            bad("R6", f"冻结意图 {i['intent_no']} cert#{cid} 冻结态异常 cert={dict(cert) if cert else None} q={dict(ql) if ql else None}")

    promoted = conn.execute("SELECT * FROM void_intent_ledger WHERE state='promoted'").fetchall()
    for i in promoted:
        v = conn.execute("SELECT id, cert_id FROM cert_void WHERE id=?", (i["void_id"],)).fetchone()
        if v and v["cert_id"] == i["cert_id"]:
            ok("R6", f"升正意图 {i['intent_no']} → cert_void#{i['void_id']}")
        else:
            bad("R6", f"升正意图 {i['intent_no']} 的 void_id={i['void_id']} 无法对应主账")

    # ---- 汇总 ----
    print("\n" + "=" * 72)
    if not mismatches:
        print(f"[RESULT] 账实对平：{n_void} 笔正式作废五对五全部一致；"
              f"残归档 {n_archive} 笔未触名额；locked={q_locked} returned={q_returned}")
        conn.close()
        return 0
    print(f"[RESULT] 联查发现 {len(mismatches)} 处账实不符：")
    for m in mismatches:
        print("  - " + m)
    conn.close()
    return 1


if __name__ == "__main__":
    sys.exit(main())
