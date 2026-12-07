# -*- coding: utf-8 -*-
"""钟表游丝校准台 · watchhair-11 void2 作废写口。

铁律（任务卡）：
1. 作废成立 = 同一事务内三写齐：
   熄签 ``final_cert(seal_state='熄', status='已作废', void_state='已作废')``
   + 双人复核边 ``cert_void_review``（两人非空且不同）
   + 原因码凭证 ``cert_void_reason``（reason_code 非空）；
2. 缺复核或缺原因码 → 作废不成立：
   - 甲案 ``void_cert``：校验前置 + 单事务，缺件直接抛 VoidIncomplete，
     不产生任何业务行（整笔撤回）；
   - 乙案 ``submit_void_intent``：意图沉 ``void_intent_ledger``、旁路凭证
     物化到 review/reason 表；齐套则冻结正式集合，``promote_intent`` 升正
     后三席改读作废集合；不齐则残作废入 ``void_archive`` 只读归档；
3. 并发争用：条件 UPDATE 抢占 + ``cert_void.cert_id`` 唯一索引兜底，
   两端争抢最多一路落成，败者 VoidConflict(409)。

走字名额（walk_quota_lock）只在正式作废事务内 locked→returned；
意图账册 / 归档残作废永不触碰名额 —— rates 不得把残作废当成名额已退回。
"""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator

from db import connect, now_iso

REASON_CODES: dict[str, str] = {
    "VOID-QUAL": "质量缺陷作废",
    "VOID-DATA": "数据错误作废",
    "VOID-DUP": "重复签发作废",
    "VOID-DAMAGE": "签章损毁作废",
    "VOID-EXPIRE": "超期复检作废",
    "VOID-OTHER": "其他原因作废",
}

REVIEW_CATEGORY = "dual_review"
REASON_CATEGORY = "reason_code"
CATEGORY_LABEL: dict[str, str] = {
    REVIEW_CATEGORY: "缺双人复核边（复核人甲/乙未齐或同一人）",
    REASON_CATEGORY: "缺作废原因码",
}

VOID_STATUS = "已作废"
SEAL_LIT = "亮"
SEAL_OFF = "熄"
VOID_NORMAL = "正常"
VOID_FROZEN = "冻结待升正"
VOID_DONE = "已作废"


class VoidError(ValueError):
    code = "VOID_ERROR"


class VoidIncomplete(VoidError):
    """要件不齐。missing 为类别 token 列表：dual_review / reason_code。"""

    code = "VOID_INCOMPLETE"

    def __init__(self, missing: list[str], fields: list[str], refs: dict | None = None,
                 message: str | None = None):
        self.missing = list(missing)
        self.fields = list(fields)
        self.labels = [CATEGORY_LABEL.get(m, m) for m in self.missing]
        self.refs = refs or {}
        text = message or ("作废要件不齐：" + "；".join(self.labels)
                           + "。缺复核或缺原因，作废不成立，整笔撤回。")
        super().__init__(text)


class VoidConflict(VoidError):
    code = "VOID_CONFLICT"


class VoidNotFound(VoidError):
    code = "VOID_NOT_FOUND"


# ---------------------------------------------------------------- 校验

def _norm(value: Any) -> str:
    return str(value if value is not None else "").strip()


def validate_payload(payload: dict | None) -> dict[str, Any]:
    """归一化并钉出缺项。纯函数，供写口与详情钉项共用。"""
    p = payload or {}
    reviewer_a = _norm(p.get("reviewer_a") or p.get("review_a") or p.get("reviewer1"))
    reviewer_b = _norm(p.get("reviewer_b") or p.get("review_b") or p.get("reviewer2"))
    reason_code = _norm(p.get("reason_code") or p.get("reason") or p.get("code"))
    reason_text = _norm(p.get("reason_text") or p.get("note") or p.get("reason_text"))

    fields: list[str] = []
    if not reviewer_a:
        fields.append("reviewer_a")
    if not reviewer_b:
        fields.append("reviewer_b")
    review_ok = bool(reviewer_a) and bool(reviewer_b) and reviewer_a != reviewer_b
    if reviewer_a and reviewer_b and reviewer_a == reviewer_b:
        fields.append("reviewers_same")
    if not reason_code:
        fields.append("reason_code")

    missing: list[str] = []
    if not review_ok:
        missing.append(REVIEW_CATEGORY)
    if not reason_code:
        missing.append(REASON_CATEGORY)

    return {
        "reviewer_a": reviewer_a,
        "reviewer_b": reviewer_b,
        "reason_code": reason_code,
        "reason_text": reason_text,
        "missing": missing,
        "missing_labels": [CATEGORY_LABEL.get(m, m) for m in missing],
        "fields": fields,
        "ok": not missing,
    }


def void_check(payload: dict | None) -> dict[str, Any]:
    """详情钉项用：不落库，只回报载荷齐套情况。"""
    return validate_payload(payload)


def _doc_no(prefix: str) -> str:
    stamp = now_iso().replace("-", "").replace(":", "").replace("+", "")
    return f"{prefix}-{stamp}-{secrets.token_hex(3)}"


def _edge_token(cert_id: int, a: str, b: str, code: str) -> str:
    raw = f"{cert_id}|{a}|{b}|{code}|{secrets.token_hex(4)}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


@contextmanager
def _tx() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _cert_by_id(conn: sqlite3.Connection, cert_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM final_cert WHERE id=?", (cert_id,)).fetchone()
    return dict(row) if row else None


def _resolve_cert_id(conn: sqlite3.Connection, payload: dict) -> int | None:
    raw_id = payload.get("cert_id") or payload.get("certId")
    if raw_id not in (None, ""):
        return int(raw_id)
    cert_no = _norm(payload.get("cert_no"))
    if cert_no:
        row = conn.execute(
            "SELECT id FROM final_cert WHERE cert_no=? ORDER BY id DESC LIMIT 1", (cert_no,)
        ).fetchone()
        if row:
            return int(row["id"])
    return None


def _quota_totals_conn(conn: sqlite3.Connection, rate_no: str | None) -> dict[str, int]:
    """在当前事务连接内统计名额锁态——必须与作废三写同一连接，才能读到
    本事务刚完成的 locked→returned（若另开连接会读到提交前旧态）。"""
    if rate_no:
        rows = conn.execute(
            "SELECT state, COUNT(*) AS c FROM walk_quota_lock WHERE rate_no=? GROUP BY state",
            (rate_no,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT state, COUNT(*) AS c FROM walk_quota_lock GROUP BY state"
        ).fetchall()
    totals = {"locked": 0, "returned": 0}
    for r in rows:
        if r["state"] in totals:
            totals[r["state"]] = int(r["c"])
    return totals


def _quota_totals(rate_no: str) -> dict[str, int]:
    from services import rates_svc
    snap = rates_svc.quota_snapshot(rate_no or None)
    return snap["totals"]


def _audit_row(conn: sqlite3.Connection, cert_id: int, action: str, detail: str, actor: str) -> None:
    conn.execute(
        "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) "
        "VALUES ('final_cert', ?, ?, ?, ?, ?)",
        (cert_id, action, detail, actor or "system", now_iso()),
    )


def _bundle_from_void(conn: sqlite3.Connection, void_id: int) -> dict[str, Any]:
    vrow = conn.execute("SELECT * FROM cert_void WHERE id=?", (void_id,)).fetchone()
    void = dict(vrow)
    rrow = conn.execute("SELECT * FROM cert_void_review WHERE id=?", (void["review_id"],)).fetchone()
    srow = conn.execute("SELECT * FROM cert_void_reason WHERE id=?", (void["reason_voucher_id"],)).fetchone()
    crow = conn.execute("SELECT * FROM final_cert WHERE id=?", (void["cert_id"],)).fetchone()
    return {
        "void": void,
        "review": dict(rrow) if rrow else None,
        "reason": dict(srow) if srow else None,
        "cert": dict(crow) if crow else None,
        "quota_totals": _quota_totals_conn(conn, void.get("rate_no") or ""),
    }


# ---------------------------------------------------------------- 甲案

def void_cert(cert_id: int, payload: dict | None, actor: str = "system") -> dict[str, Any]:
    """甲案原子作废：校验前置；同事务熄签+复核边+原因码+名额退回。

    缺件抛 VoidIncomplete 且零写入；并发落败抛 VoidConflict。
    """
    check = validate_payload(payload)
    if not check["ok"]:
        raise VoidIncomplete(check["missing"], check["fields"])
    actor = _norm(actor) or check.get("reviewer_a") or "system"
    ts = now_iso()

    try:
        with _tx() as conn:
            cert = _cert_by_id(conn, int(cert_id))
            if cert is None:
                raise VoidNotFound(f"出厂检定签不存在: id={cert_id}")
            already = conn.execute(
                "SELECT id FROM cert_void WHERE cert_id=?", (cert["id"],)
            ).fetchone()
            if (already or cert.get("void_state") == VOID_DONE
                    or cert.get("status") == VOID_STATUS or cert.get("seal_state") == SEAL_OFF):
                raise VoidConflict(f"检定签 {cert.get('cert_no')} 已作废，两端争抢最多一路落成")

            # 抢占式熄签：条件更新，并发下只有一路 rowcount=1
            claim = conn.execute(
                "UPDATE final_cert SET status=?, seal_state=?, void_state=?, updated_at=? "
                "WHERE id=? AND COALESCE(void_state,'正常')=? AND COALESCE(seal_state,'亮')=?",
                (VOID_STATUS, SEAL_OFF, VOID_DONE, ts, cert["id"], VOID_NORMAL, SEAL_LIT),
            )
            if claim.rowcount != 1:
                raise VoidConflict(f"检定签 {cert.get('cert_no')} 作废抢占失败：已有并发一路落成")

            review_token = _edge_token(cert["id"], check["reviewer_a"], check["reviewer_b"],
                                       check["reason_code"])
            review_cur = conn.execute(
                "INSERT INTO cert_void_review(void_id, intent_no, cert_id, reviewer_a, reviewer_b, "
                "edge_kind, edge_token, actor, created_at) VALUES (NULL, NULL, ?, ?, ?, '双人复核', ?, ?, ?)",
                (cert["id"], check["reviewer_a"], check["reviewer_b"], review_token, actor, ts),
            )
            review_id = int(review_cur.lastrowid)
            voucher_no = _doc_no("VOUCHER")
            reason_cur = conn.execute(
                "INSERT INTO cert_void_reason(void_id, intent_no, cert_id, reason_code, reason_text, "
                "voucher_no, actor, created_at) VALUES (NULL, NULL, ?, ?, ?, ?, ?, ?)",
                (cert["id"], check["reason_code"], check["reason_text"], voucher_no, actor, ts),
            )
            reason_id = int(reason_cur.lastrowid)

            void_no = _doc_no("VOID")
            void_cur = conn.execute(
                "INSERT INTO cert_void(void_no, cert_id, cert_no, rate_no, intent_no, mode, state, "
                "reason_code, reason_text, reviewer_a, reviewer_b, review_id, reason_voucher_id, "
                "quota_lock_id, actor, idem_key, created_at, committed_at) "
                "VALUES (?,?,?,?,NULL,'alpha','committed',?,?,?,?,?,?,NULL,?,?,?,?)",
                (void_no, cert["id"], cert.get("cert_no") or "", cert.get("rate_no") or "",
                 check["reason_code"], check["reason_text"], check["reviewer_a"], check["reviewer_b"],
                 review_id, reason_id, actor, f"alpha:{cert['id']}:{review_token}", ts, ts),
            )
            void_id = int(void_cur.lastrowid)
            conn.execute("UPDATE cert_void_review SET void_id=? WHERE id=?", (void_id, review_id))
            conn.execute("UPDATE cert_void_reason SET void_id=? WHERE id=?", (void_id, reason_id))

            quota_lock_id: int | None = None
            lock = conn.execute(
                "SELECT id FROM walk_quota_lock WHERE cert_id=?", (cert["id"],)
            ).fetchone()
            if lock:
                qcur = conn.execute(
                    "UPDATE walk_quota_lock SET state='returned', void_id=?, returned_at=? "
                    "WHERE id=? AND state='locked'",
                    (void_id, ts, int(lock["id"])),
                )
                if qcur.rowcount == 1:
                    quota_lock_id = int(lock["id"])
                conn.execute("UPDATE cert_void SET quota_lock_id=? WHERE id=?",
                             (quota_lock_id, void_id))

            _audit_row(
                conn, cert["id"], "void",
                f"甲案同事务作废落成 void_no={void_no} reason={check['reason_code']} "
                f"复核边={check['reviewer_a']}/{check['reviewer_b']} 名额退回={quota_lock_id is not None}",
                actor,
            )
            bundle = _bundle_from_void(conn, void_id)
    except sqlite3.IntegrityError as exc:
        # cert_void(cert_id) 唯一索引 / 单号冲突 —— 并发落败的数据库兜底
        raise VoidConflict(f"并发作废被唯一约束拦截，仅一路落成：{exc}") from exc

    bundle.update({"ok": True, "mode": "alpha"})
    return bundle


# ---------------------------------------------------------------- 乙案

def submit_void_intent(payload: dict | None, actor: str = "system") -> dict[str, Any]:
    """乙案：作废意图沉账 + 物化旁路凭证。

    齐套 → intent=pending 并冻结正式签，返回 promoted=False（待升正）；
    不齐 → intent=archived + void_archive 残作废归档，随后抛 VoidIncomplete
    （异常 refs 带 intent_no/archive_no，HTTP 层回 400）。
    """
    check = validate_payload(payload)
    actor = _norm(actor) or "system"
    ts = now_iso()
    refs: dict[str, str] = {}

    try:
        with _tx() as conn:
            cert_id = _resolve_cert_id(conn, payload or {})
            if cert_id is None:
                raise VoidNotFound("作废意图必须提供 cert_id 或 cert_no")
            cert = _cert_by_id(conn, cert_id)
            if cert is None:
                raise VoidNotFound(f"出厂检定签不存在: id={cert_id}")
            if (cert.get("void_state") == VOID_DONE or cert.get("status") == VOID_STATUS
                    or cert.get("seal_state") == SEAL_OFF):
                raise VoidConflict(f"检定签 {cert.get('cert_no')} 已正式作废，不能再沉作废意图")

            intent_no = _doc_no("INTENT")
            edge_token = _edge_token(
                cert_id, check["reviewer_a"] or "MISSING",
                check["reviewer_b"] or "MISSING", check["reason_code"] or "MISSING",
            )
            review_cur = conn.execute(
                "INSERT INTO cert_void_review(void_id, intent_no, cert_id, reviewer_a, reviewer_b, "
                "edge_kind, edge_token, actor, created_at) VALUES (NULL, ?, ?, ?, ?, '双人复核', ?, ?, ?)",
                (intent_no, cert_id, check["reviewer_a"], check["reviewer_b"], edge_token, actor, ts),
            )
            review_id = int(review_cur.lastrowid)
            voucher_no = _doc_no("VOUCHER")
            reason_cur = conn.execute(
                "INSERT INTO cert_void_reason(void_id, intent_no, cert_id, reason_code, reason_text, "
                "voucher_no, actor, created_at) VALUES (NULL, ?, ?, ?, ?, ?, ?, ?)",
                (intent_no, cert_id, check["reason_code"], check["reason_text"],
                 voucher_no, actor, ts),
            )
            reason_id = int(reason_cur.lastrowid)

            complete = check["ok"]
            state = "pending" if complete else "archived"
            freeze_token = secrets.token_hex(12) if complete else None
            missing_json = json.dumps(check["missing"], ensure_ascii=False)
            payload_json = json.dumps(
                {"review_id": review_id, "reason_voucher_id": reason_id,
                 "payload": payload or {}}, ensure_ascii=False, default=str,
            )
            intent_cur = conn.execute(
                "INSERT INTO void_intent_ledger(intent_no, cert_id, cert_no, rate_no, reason_code, "
                "reason_text, reviewer_a, reviewer_b, payload_json, state, freeze_token, missing_json, "
                "actor, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (intent_no, cert_id, cert.get("cert_no") or "", cert.get("rate_no") or "",
                 check["reason_code"], check["reason_text"], check["reviewer_a"], check["reviewer_b"],
                 payload_json, state, freeze_token, missing_json, actor, ts, ts),
            )
            intent_id = int(intent_cur.lastrowid)

            archive_row: dict[str, Any] | None = None
            if not complete:
                archive_no = _doc_no("ARCH")
                kind = "残作废·" + "/".join(check["missing_labels"])
                snapshot = json.dumps(
                    {"cert": cert, "review_id": review_id, "reason_voucher_id": reason_id,
                     "check": check}, ensure_ascii=False, default=str,
                )
                arc_cur = conn.execute(
                    "INSERT INTO void_archive(archive_no, intent_no, cert_id, cert_no, residual_kind, "
                    "missing_json, missing_zh, snapshot_json, actor, created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (archive_no, intent_no, cert_id, cert.get("cert_no") or "", kind,
                     missing_json, "、".join(check["missing_labels"]), snapshot, actor, ts),
                )
                archive_id = int(arc_cur.lastrowid)
                conn.execute(
                    "UPDATE void_intent_ledger SET archive_id=?, updated_at=? WHERE id=?",
                    (archive_id, ts, intent_id),
                )
                _audit_row(conn, cert_id, "void_intent_archive",
                           f"乙案残作废沉只读归档 intent={intent_no} archive={archive_no} "
                           f"缺={check['missing']}", actor)
                refs = {"intent_no": intent_no, "archive_no": archive_no}
                archive_row = dict(conn.execute(
                    "SELECT * FROM void_archive WHERE id=?", (archive_id,)).fetchone())
            else:
                freeze = conn.execute(
                    "UPDATE final_cert SET void_state=?, freeze_token=?, updated_at=? "
                    "WHERE id=? AND COALESCE(void_state,'正常')=? AND COALESCE(seal_state,'亮')=?",
                    (VOID_FROZEN, freeze_token, ts, cert_id, VOID_NORMAL, SEAL_LIT),
                )
                if freeze.rowcount != 1:
                    raise VoidConflict(f"正式集合冻结失败：检定签 {cert.get('cert_no')} 状态已变")
                _audit_row(conn, cert_id, "void_intent_freeze",
                           f"乙案作废意图沉账并冻结正式集合 intent={intent_no} "
                           f"reason={check['reason_code']} 复核={check['reviewer_a']}/{check['reviewer_b']}",
                           actor)

            intent_row = dict(conn.execute(
                "SELECT * FROM void_intent_ledger WHERE id=?", (intent_id,)).fetchone())
            review_row = dict(conn.execute(
                "SELECT * FROM cert_void_review WHERE id=?", (review_id,)).fetchone())
            reason_row = dict(conn.execute(
                "SELECT * FROM cert_void_reason WHERE id=?", (reason_id,)).fetchone())
            cert_row = _cert_by_id(conn, cert_id)
    except sqlite3.IntegrityError as exc:
        raise VoidConflict(f"作废意图并发冲突，仅一路落账：{exc}") from exc
    except VoidError:
        raise

    if not complete:
        err = VoidIncomplete(check["missing"], check["fields"], refs=refs)
        err.intent = intent_row  # type: ignore[attr-defined]
        err.archive = archive_row  # type: ignore[attr-defined]
        raise err

    return {
        "ok": True, "promoted": False, "intent": intent_row,
        "review": review_row, "reason": reason_row, "cert": cert_row,
        "missing": [],
    }


def promote_intent(intent_no: str, actor: str = "system") -> dict[str, Any]:
    """乙案升正：把冻结的正式集合切换为已作废集合，凭证链到正式主账。"""
    actor = _norm(actor) or "system"
    ts = now_iso()
    try:
        with _tx() as conn:
            irow = conn.execute(
                "SELECT * FROM void_intent_ledger WHERE intent_no=?", (intent_no,)
            ).fetchone()
            if irow is None:
                raise VoidNotFound(f"作废意图不存在: {intent_no}")
            intent = dict(irow)

            if intent["state"] == "promoted" and intent.get("void_id"):
                bundle = _bundle_from_void(conn, int(intent["void_id"]))
                bundle.update({"ok": True, "mode": "beta", "promoted": True,
                               "idempotent": True, "intent": intent})
                return bundle
            if intent["state"] == "archived":
                raise VoidConflict(
                    f"残作废 {intent_no} 已沉入只读归档（{intent.get('missing_json')}），不得升正"
                )

            check = validate_payload({
                "reviewer_a": intent.get("reviewer_a"),
                "reviewer_b": intent.get("reviewer_b"),
                "reason_code": intent.get("reason_code"),
                "reason_text": intent.get("reason_text"),
            })
            if not check["ok"]:
                raise VoidIncomplete(check["missing"], check["fields"],
                                     refs={"intent_no": intent_no})

            cert_id = int(intent["cert_id"])
            cert = _cert_by_id(conn, cert_id)
            if cert is None:
                raise VoidNotFound(f"出厂检定签不存在: id={cert_id}")
            already = conn.execute("SELECT id FROM cert_void WHERE cert_id=?", (cert_id,)).fetchone()
            if (already or cert.get("status") == VOID_STATUS
                    or cert.get("seal_state") == SEAL_OFF):
                raise VoidConflict("该签已正式作废，升正重复落空")

            claim = conn.execute(
                "UPDATE final_cert SET status=?, seal_state=?, void_state=?, freeze_token=NULL, updated_at=? "
                "WHERE id=? AND COALESCE(void_state,'正常') IN (?,?) AND COALESCE(seal_state,'亮')=?",
                (VOID_STATUS, SEAL_OFF, VOID_DONE, ts, cert_id, VOID_NORMAL, VOID_FROZEN, SEAL_LIT),
            )
            if claim.rowcount != 1:
                raise VoidConflict("升正抢占失败：正式签状态已被并发改变")

            review = conn.execute(
                "SELECT * FROM cert_void_review WHERE intent_no=? ORDER BY id LIMIT 1", (intent_no,)
            ).fetchone()
            reason = conn.execute(
                "SELECT * FROM cert_void_reason WHERE intent_no=? ORDER BY id LIMIT 1", (intent_no,)
            ).fetchone()
            if review is None or reason is None:
                raise VoidError("旁路复核边/原因凭证缺失，无法升正")
            review_id, reason_id = int(review["id"]), int(reason["id"])

            void_no = _doc_no("VOID")
            void_cur = conn.execute(
                "INSERT INTO cert_void(void_no, cert_id, cert_no, rate_no, intent_no, mode, state, "
                "reason_code, reason_text, reviewer_a, reviewer_b, review_id, reason_voucher_id, "
                "quota_lock_id, actor, idem_key, created_at, committed_at) "
                "VALUES (?,?,?,?,?, 'beta','committed',?,?,?,?,?,?,NULL,?,?,?,?)",
                (void_no, cert_id, cert.get("cert_no") or "", cert.get("rate_no") or "", intent_no,
                 check["reason_code"], check["reason_text"], check["reviewer_a"], check["reviewer_b"],
                 review_id, reason_id, actor, f"beta:{intent_no}", ts, ts),
            )
            void_id = int(void_cur.lastrowid)
            conn.execute("UPDATE cert_void_review SET void_id=? WHERE id=?", (void_id, review_id))
            conn.execute("UPDATE cert_void_reason SET void_id=? WHERE id=?", (void_id, reason_id))

            quota_lock_id: int | None = None
            lock = conn.execute("SELECT id FROM walk_quota_lock WHERE cert_id=?", (cert_id,)).fetchone()
            if lock:
                qcur = conn.execute(
                    "UPDATE walk_quota_lock SET state='returned', void_id=?, returned_at=? "
                    "WHERE id=? AND state='locked'",
                    (void_id, ts, int(lock["id"])),
                )
                if qcur.rowcount == 1:
                    quota_lock_id = int(lock["id"])
                conn.execute("UPDATE cert_void SET quota_lock_id=? WHERE id=?",
                             (quota_lock_id, void_id))

            conn.execute(
                "UPDATE void_intent_ledger SET state='promoted', void_id=?, updated_at=?, promoted_at=? WHERE id=?",
                (void_id, ts, ts, int(intent["id"])),
            )
            _audit_row(conn, cert_id, "void_promote",
                        f"乙案升正完成 intent={intent_no} void_no={void_no}：走字改读作废集合、签改读作废集合",
                        actor)
            bundle = _bundle_from_void(conn, void_id)
            bundle["intent"] = dict(conn.execute(
                "SELECT * FROM void_intent_ledger WHERE id=?", (int(intent["id"]),)).fetchone())
    except sqlite3.IntegrityError as exc:
        raise VoidConflict(f"升正并发冲突，仅一路落成：{exc}") from exc

    bundle.update({"ok": True, "mode": "beta", "promoted": True})
    return bundle


# ---------------------------------------------------------------- 读口 / 对账

def list_voids(limit: int = 200) -> list[dict[str, Any]]:
    """签发列表的作废附页：正式作废主账联带双人复核边与原因码凭证。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM cert_void ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            v = dict(r)
            rv = conn.execute("SELECT * FROM cert_void_review WHERE id=?", (v.get("review_id"),)).fetchone()
            rs = conn.execute("SELECT * FROM cert_void_reason WHERE id=?", (v.get("reason_voucher_id"),)).fetchone()
            c = conn.execute("SELECT * FROM final_cert WHERE id=?", (v.get("cert_id"),)).fetchone()
            v["review"] = dict(rv) if rv else None
            v["reason"] = dict(rs) if rs else None
            v["cert"] = dict(c) if c else None
            out.append(v)
    return out


def list_intents(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM void_intent_ledger ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def list_archive(limit: int = 200) -> list[dict[str, Any]]:
    """残作废只读归档（本服务只插入，不提供更新/删除口）。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM void_archive ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def void_detail(cert_id: int, draft: dict | None = None) -> dict[str, Any]:
    """详情钉项：有草稿载荷先钉草稿缺项；否则回报已落账状态与齐套清单。"""
    with connect() as conn:
        cert = _cert_by_id(conn, int(cert_id))
        vrow = conn.execute(
            "SELECT * FROM cert_void WHERE cert_id=? ORDER BY id DESC LIMIT 1", (cert_id,)
        ).fetchone()
        irow = conn.execute(
            "SELECT * FROM void_intent_ledger WHERE cert_id=? ORDER BY id DESC LIMIT 1", (cert_id,)
        ).fetchone()
        arow = conn.execute(
            "SELECT * FROM void_archive WHERE cert_id=? ORDER BY id DESC LIMIT 1", (cert_id,)
        ).fetchone()
    void = dict(vrow) if vrow else None
    intent = dict(irow) if irow else None
    archive = dict(arow) if arow else None

    if draft is not None:
        check = validate_payload(draft)
    elif void is not None:
        check = validate_payload({
            "reviewer_a": void.get("reviewer_a"), "reviewer_b": void.get("reviewer_b"),
            "reason_code": void.get("reason_code"),
        })
    elif intent is not None:
        try:
            saved = json.loads(intent.get("payload_json") or "{}")
        except json.JSONDecodeError:
            saved = {}
        check = validate_payload(saved.get("payload") or saved)
    else:
        check = validate_payload({})

    return {
        "cert": cert,
        "void": void,
        "intent": intent,
        "archive": archive,
        "checklist": {
            "dual_review": REVIEW_CATEGORY not in check["missing"],
            "reason_code": REASON_CATEGORY not in check["missing"],
            "complete": check["ok"],
        },
        "missing": check["missing"],
        "missing_labels": check["missing_labels"],
    }


def reconcile() -> dict[str, Any]:
    """复核原因凭证跨表双写联查：账实核对（签态/主账/边/码/名额五对五）。"""
    items: list[dict[str, Any]] = []
    counts = {
        "formal_voids": 0,
        "review_edges": 0,
        "reason_vouchers": 0,
        "intents_pending": 0,
        "intents_archived": 0,
        "archive_rows": 0,
        "quota_locked": 0,
        "quota_returned": 0,
    }
    with connect() as conn:
        voids = conn.execute("SELECT * FROM cert_void ORDER BY id").fetchall()
        counts["formal_voids"] = len(voids)
        counts["review_edges"] = int(conn.execute(
            "SELECT COUNT(*) AS c FROM cert_void_review WHERE void_id IS NOT NULL").fetchone()["c"])
        counts["reason_vouchers"] = int(conn.execute(
            "SELECT COUNT(*) AS c FROM cert_void_reason WHERE void_id IS NOT NULL").fetchone()["c"])
        counts["intents_pending"] = int(conn.execute(
            "SELECT COUNT(*) AS c FROM void_intent_ledger WHERE state='pending'").fetchone()["c"])
        counts["intents_archived"] = int(conn.execute(
            "SELECT COUNT(*) AS c FROM void_intent_ledger WHERE state='archived'").fetchone()["c"])
        counts["archive_rows"] = int(conn.execute(
            "SELECT COUNT(*) AS c FROM void_archive").fetchone()["c"])
        for q in conn.execute("SELECT state, COUNT(*) AS c FROM walk_quota_lock GROUP BY state"):
            if q["state"] == "returned":
                counts["quota_returned"] = int(q["c"])
            elif q["state"] == "locked":
                counts["quota_locked"] = int(q["c"])

        formal_cert_ids: set[int] = set()
        for v in voids:
            formal_cert_ids.add(int(v["cert_id"]))
            mismatches: list[str] = []
            cert = conn.execute("SELECT * FROM final_cert WHERE id=?", (v["cert_id"],)).fetchone()
            if cert is None:
                mismatches.append("final_cert 签记录缺失")
            elif cert["status"] != VOID_STATUS or cert["seal_state"] != SEAL_OFF \
                    or cert["void_state"] != VOID_DONE:
                mismatches.append("签态与作废主账不一致（应 status=已作废/seal=熄/void_state=已作废）")
            rv = conn.execute("SELECT * FROM cert_void_review WHERE id=?", (v["review_id"],)).fetchone()
            if (rv is None or not rv["reviewer_a"] or not rv["reviewer_b"]
                    or rv["reviewer_a"] == rv["reviewer_b"] or rv["void_id"] != v["id"]):
                mismatches.append("双人复核边缺失/未链回/复核人不全或同一人")
            rs = conn.execute("SELECT * FROM cert_void_reason WHERE id=?", (v["reason_voucher_id"],)).fetchone()
            if rs is None or not rs["reason_code"] or rs["void_id"] != v["id"]:
                mismatches.append("作废原因码凭证缺失或未链回")
            ql = conn.execute("SELECT * FROM walk_quota_lock WHERE cert_id=?", (v["cert_id"],)).fetchone()
            if ql is None or ql["state"] != "returned" or ql["void_id"] != v["id"]:
                mismatches.append("走字名额未在作废事务内退回（账实不符）")
            items.append({
                "cert_id": int(v["cert_id"]), "void_no": v["void_no"],
                "mode": v["mode"], "ok": not mismatches, "mismatches": mismatches,
            })

        # 脏态扫描：签已呈作废态却没有正式主账（只熄签章徽的半修/历史脏数据）
        dirty = conn.execute(
            "SELECT * FROM final_cert WHERE COALESCE(status,'')=? "
            "OR COALESCE(seal_state,'亮')=? OR COALESCE(void_state,'正常')=?",
            (VOID_STATUS, SEAL_OFF, VOID_DONE),
        ).fetchall()
        for c in dirty:
            if int(c["id"]) in formal_cert_ids:
                continue
            items.append({
                "cert_id": int(c["id"]), "void_no": None, "mode": None, "ok": False,
                "mismatches": ["签徽已灭但无作废主账、双人复核边与原因码（半修脏态/残作废升正缺失）"],
            })

    return {"ok": all(it["ok"] for it in items), "items": items, "counts": counts}


def gate_bundle() -> dict[str, Any]:
    """检定闸向 hair_gate 暴露的作废闸状态。"""
    rec = reconcile()
    return {
        "gate": "void2",
        "rule": "作废同事务三写：熄签+双人复核边+原因码；缺件整笔撤回；并发仅一路落成",
        "transactional": True,
        "reconcile_ok": rec["ok"],
        "counts": rec["counts"],
        "violations": [it for it in rec["items"] if not it["ok"]],
    }
