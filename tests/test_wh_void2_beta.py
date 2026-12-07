# -*- coding: utf-8 -*-
"""watchhair-11 · void2 · 乙案（beta）：意图沉账 + 旁路凭证 + 冻结/升正/归档。

契约（任务卡原文落点）：
- 作废意图先沉切流账册（void_intent_ledger）并物化旁路凭证
  （cert_void_review / cert_void_reason 带 intent_no）；
- 正式集合先冻结（final_cert.void_state=冻结待升正，签章仍亮、名额仍锁）；
- 升正完成后：走字改读已作废集合（名额退回）、签改读作废集合（签熄）；
- 残作废（复核/原因不齐的意图）沉入只读归档 void_archive；
- 失败测乙：rates 不得把残作废当成名额已退回。
"""
from __future__ import annotations

import json

import pytest

from conftest import complete_void_payload
from services import certs_svc, rates_svc, temps_svc, void_svc


def _http_json(wh, method, path, body=None, token=None):
    st, raw, ctype, _setc, _delc, _redir = wh.http(method, path, body, token)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        data = {"_raw": raw.decode("utf-8", "replace")}
    return st, data


def test_beta_port_exists(wh):
    assert callable(getattr(void_svc, "submit_void_intent", None))
    assert callable(getattr(void_svc, "promote_intent", None))
    assert callable(getattr(void_svc, "list_archive", None))


def test_incomplete_intent_sinks_residual_to_readonly_archive_and_keeps_quota_locked(wh):
    """失败测乙核心：残作废（缺复核/原因）归档后，rates 仍按名额锁定，绝不退回。"""
    chain = wh.chain("B-RES")
    cert_id = chain["cert"]["id"]
    rate_no = chain["keys"]["rate_no"]
    temp_no = chain["keys"]["temp_no"]
    token = wh.login_token()

    bad = {
        "cert_id": cert_id,
        "reason_code": "",
        "reason_text": "材料不全",
        "reviewer_a": "复核甲",
        "reviewer_b": "",
    }
    with pytest.raises(void_svc.VoidIncomplete) as ei:
        void_svc.submit_void_intent(bad, actor="dispatcher")
    assert set(ei.value.missing) == {"dual_review", "reason_code"}
    refs = ei.value.refs or {}
    assert refs.get("intent_no") and refs.get("archive_no")

    # HTTP 同拒，但残作废已沉账归档
    st, data = _http_json(wh, "POST", "/api/certs/void-intents", bad, token)
    assert st == 400 and data["code"] == "VOID_INCOMPLETE"
    assert data.get("archive_no")

    # 切流账册：意图在案且状态=archived（残作废）
    intents = void_svc.list_intents()
    mine = [i for i in intents if i["cert_id"] == cert_id]
    assert len(mine) == 2  # 服务层一次 + HTTP 一次
    assert all(i["state"] == "archived" for i in mine)

    # 只读归档：每笔残作废一条
    archives = void_svc.list_archive()
    ar = [a for a in archives if a["cert_id"] == cert_id]
    assert len(ar) == 2
    assert all(a["residual_kind"] for a in ar)
    assert all("复核" in a["missing_zh"] or "原因" in a["missing_zh"] for a in ar)

    # 旁路凭证已物化（跨表双写），但带 intent_no、void_id 为空
    reviews = wh.conn().execute(
        "SELECT * FROM cert_void_review WHERE cert_id=?", (cert_id,)
    ).fetchall()
    reasons = wh.conn().execute(
        "SELECT * FROM cert_void_reason WHERE cert_id=?", (cert_id,)
    ).fetchall()
    assert len(reviews) == 2 and len(reasons) == 2
    assert all(r["intent_no"] for r in reviews)
    assert all(r["void_id"] is None for r in reviews)
    assert all(r["intent_no"] for r in reasons)
    assert all(r["void_id"] is None for r in reasons)

    # 正式集合未动：签仍亮、状态仍已签发、未冻结、无正式作废主账
    cert = certs_svc.get_item(cert_id)
    assert cert["status"] == "已签发"
    assert cert["seal_state"] == "亮"
    assert cert["void_state"] == "正常"
    assert wh.count("cert_void") == 0

    # ★失败测乙：rates 把残作废当成名额已退回 → 本断言钉红该假绿
    q = rates_svc.quota_snapshot(rate_no)
    assert q["totals"] == {"locked": 1, "returned": 0}, q
    lock = wh.conn().execute(
        "SELECT state, void_id FROM walk_quota_lock WHERE cert_id=?", (cert_id,)
    ).fetchone()
    assert lock["state"] == "locked" and lock["void_id"] is None

    # rates 的已作废集合不得收录残作废签
    voided = rates_svc.voided_set()
    assert [c for c in voided if c["id"] == cert_id] == []

    # 温补席仍读有效，不出现「作废空」
    tv = temps_svc.void_view()
    trow = next(r for r in tv["items"] if r["temp_no"] == temp_no)
    assert trow["voided"] is False and trow["read_state"] == "有效"

    # 归档只读：HTTP 不存在任何写归档的路由（POST 归档路径 404）
    st, _ = _http_json(wh, "POST", "/api/certs/void-archive", {}, token)
    assert st == 404
    st, arc = _http_json(wh, "GET", "/api/certs/void-archive", token=token)
    assert st == 200 and arc["total"] == 2


def test_complete_intent_freezes_formal_set_until_promote_then_switches_reads(wh):
    """齐套意图：先冻结（签亮/额锁），升正后三席改读作废集合。"""
    chain = wh.chain("B-OK")
    cert_id = chain["cert"]["id"]
    rate_no = chain["keys"]["rate_no"]
    temp_no = chain["keys"]["temp_no"]
    token = wh.login_token()

    payload = complete_void_payload(cert_id=cert_id)
    st, data = _http_json(wh, "POST", "/api/certs/void-intents", payload, token)
    assert st == 200, data
    assert data["promoted"] is False
    intent_no = data["intent"]["intent_no"]

    # 冻结期：正式集合先冻结，但签章不熄、名额不退回
    cert = certs_svc.get_item(cert_id)
    assert cert["seal_state"] == "亮"
    assert cert["status"] == "已签发"
    assert cert["void_state"] == "冻结待升正"
    assert cert["freeze_token"]
    assert wh.count("cert_void") == 0
    assert rates_svc.quota_snapshot(rate_no)["totals"] == {"locked": 1, "returned": 0}
    assert next(
        (r for r in temps_svc.void_view()["items"] if r["temp_no"] == temp_no),
        None,
    )["voided"] is False

    # 升正
    st, prom = _http_json(
        wh, "POST", f"/api/certs/void-intents/{intent_no}/promote", {}, token
    )
    assert st == 200, prom
    assert prom["ok"] is True and prom["mode"] == "beta"
    # 升正响应包内名额汇总同为提交后态（残/冻结期的 locked 已在升正事务内退回）。
    assert prom["quota_totals"] == {"locked": 0, "returned": 1}, prom.get("quota_totals")

    # 签改读作废集合
    cert = certs_svc.get_item(cert_id)
    assert cert["status"] == "已作废" and cert["seal_state"] == "熄"
    assert cert["void_state"] == "已作废"
    voided = rates_svc.voided_set()
    assert any(c["id"] == cert_id and c["seal_state"] == "熄" for c in voided)

    # 走字改读：名额退回
    assert rates_svc.quota_snapshot(rate_no)["totals"] == {"locked": 0, "returned": 1}

    # 温补改读作废空
    trow = next(r for r in temps_svc.void_view()["items"] if r["temp_no"] == temp_no)
    assert trow["voided"] is True and trow["read_state"] == "作废空"

    # 凭证不重复：意图期物化的同一对边/凭证被升正链到正式主账
    assert wh.count("cert_void") == 1
    assert wh.count("cert_void_review", "cert_id=?", (cert_id,)) == 1
    assert wh.count("cert_void_reason", "cert_id=?", (cert_id,)) == 1
    v = void_svc.list_voids()[0]
    assert v["mode"] == "beta" and v["intent_no"] == intent_no
    assert v["review"]["void_id"] == v["id"]
    assert v["reason"]["void_id"] == v["id"]

    rec = void_svc.reconcile()
    assert rec["ok"] is True, rec

    # 升正幂等：再升一次不产生第二笔
    again = void_svc.promote_intent(intent_no, actor="dispatcher")
    assert again["void"]["id"] == v["id"]
    assert wh.count("cert_void") == 1
    assert rates_svc.quota_snapshot(rate_no)["totals"] == {"locked": 0, "returned": 1}


def test_archived_residual_cannot_be_promoted(wh):
    """残归档意图禁止升正；正式签始终不动。"""
    chain = wh.chain("B-ARCH")
    cert_id = chain["cert"]["id"]
    with pytest.raises(void_svc.VoidIncomplete) as ei:
        void_svc.submit_void_intent(
            {"cert_id": cert_id, "reason_code": "X", "reviewer_a": "", "reviewer_b": ""},
            actor="dispatcher",
        )
    intent_no = ei.value.refs["intent_no"]
    with pytest.raises(void_svc.VoidConflict):
        void_svc.promote_intent(intent_no, actor="dispatcher")
    cert = certs_svc.get_item(cert_id)
    assert cert["seal_state"] == "亮" and cert["void_state"] == "正常"
    assert wh.count("cert_void") == 0


def test_cross_table_voucher_joint_reconcile_accounts_match(wh):
    """复核原因凭证跨表双写后，联查核对账实：alpha 与 beta 各一笔全部对平。"""
    a = wh.chain("B-XA")
    void_svc.void_cert(a["cert"]["id"], complete_void_payload(), actor="dispatcher")

    b = wh.chain("B-XB")
    intent = void_svc.submit_void_intent(
        complete_void_payload(cert_id=b["cert"]["id"]), actor="dispatcher"
    )
    void_svc.promote_intent(intent["intent"]["intent_no"], actor="dispatcher")

    rec = void_svc.reconcile()
    assert rec["ok"] is True, rec
    assert rec["counts"]["formal_voids"] == 2
    assert rec["counts"]["review_edges"] == 2
    assert rec["counts"]["reason_vouchers"] == 2
    assert rec["counts"]["quota_returned"] == 2
    assert rec["counts"]["quota_locked"] == 0

    # 联查结果逐笔带齐复核边与原因码（账实）
    for v in void_svc.list_voids():
        assert v["review"]["reviewer_a"] and v["review"]["reviewer_b"]
        assert v["review"]["reviewer_a"] != v["review"]["reviewer_b"]
        assert v["reason"]["reason_code"]
        assert v["cert"]["seal_state"] == "熄"

    token = wh.login_token()
    st, data = _http_json(wh, "GET", "/api/certs/void-reconcile", token=token)
    assert st == 200 and data["ok"] is True
    st, intents = _http_json(wh, "GET", "/api/certs/void-intents", token=token)
    assert st == 200
    assert any(i["state"] == "promoted" for i in intents["items"])
