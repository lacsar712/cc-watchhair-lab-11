# -*- coding: utf-8 -*-
"""watchhair-11 · void2 · 甲案（alpha）：同事务作废口。

契约（任务卡原文落点）：
- 作废写口须在同事务内「熄签 + 落双人复核边 + 写原因码」；
- 缺复核或缺原因码 → 作废不成立，整笔撤回：签章不熄、作废计数不涨、
  走字名额仍锁、温补读作废空不成立；
- 签发列表 / 复核附页 / 原因进度同拒；详情钉出缺项；
- 半修（只熄签章徽、不落复核边）必须被本文件钉红。
"""
from __future__ import annotations

import json

import pytest

from conftest import complete_void_payload
from services import certs_svc, rates_svc, temps_svc, void_svc


def _http_json(wh, method, path, body=None, token=None):
    st, raw, ctype, _setc, _delc, _redir = wh.http(method, path, body, token)
    data = json.loads(raw.decode("utf-8"))
    return st, data


def test_red_contract_void_port_exists(wh):
    """红灯锚点：作废口必须是 void_svc.void_cert，而不是直接改状态。"""
    assert callable(getattr(void_svc, "void_cert", None))
    assert callable(getattr(void_svc, "validate_payload", None))


@pytest.mark.parametrize("payload,expect_missing", [
    ({"reason_code": "VOID-QUAL", "reason_text": "有原因",
      "reviewer_a": "", "reviewer_b": ""}, {"dual_review"}),
    ({"reason_code": "VOID-QUAL", "reviewer_a": "复核甲", "reviewer_b": ""},
     {"dual_review"}),
    ({"reason_code": "VOID-QUAL", "reviewer_a": "复核甲", "reviewer_b": "复核甲"},
     {"dual_review"}),  # 双人复核不得同一人
    ({"reason_code": "", "reviewer_a": "复核甲", "reviewer_b": "复核乙"},
     {"reason_code"}),
    ({}, {"dual_review", "reason_code"}),
])
def test_missing_review_or_reason_rolls_back_entire_void(wh, payload, expect_missing):
    """缺复核 / 缺原因码：整笔回滚，三表零落，签徽仍亮，名额仍锁。"""
    chain = wh.chain("A-ROLL")
    cert_id = chain["cert"]["id"]
    rate_no = chain["keys"]["rate_no"]
    token = wh.login_token()

    before = certs_svc.get_item(cert_id)
    assert before["status"] == "已签发"
    assert before["seal_state"] == "亮"

    quota_before = rates_svc.quota_snapshot(rate_no)
    assert quota_before["totals"] == {"locked": 1, "returned": 0}

    # 服务层：必须抛 VoidIncomplete，并钉出缺项类别
    with pytest.raises(void_svc.VoidIncomplete) as ei:
        void_svc.void_cert(cert_id, payload, actor="dispatcher")
    assert set(ei.value.missing) == expect_missing
    labels = "|".join(ei.value.labels)
    if "dual_review" in expect_missing:
        assert "复核" in labels
    if "reason_code" in expect_missing:
        assert "原因" in labels

    # HTTP 写口同拒（400 + missing 钉项）
    st, data = _http_json(wh, "POST", f"/api/certs/{cert_id}/void", payload, token)
    assert st == 400, data
    assert data["code"] == "VOID_INCOMPLETE"
    assert set(data["missing"]) == expect_missing

    # 签章席：签徽不熄、状态仍是已签发（半修「签徽已灭」在此被钉死）
    after = certs_svc.get_item(cert_id)
    assert after["status"] == "已签发"
    assert after["seal_state"] == "亮"
    assert after["void_state"] == "正常"

    # 作废计数不涨；三张凭证表整笔撤回、零落
    summary = certs_svc.summarize()
    assert summary["void_count"] == 0
    assert summary["seal_extinguished"] == 0
    assert wh.count("cert_void") == 0
    assert wh.count("cert_void_review") == 0
    assert wh.count("cert_void_reason") == 0
    assert wh.count("void_intent_ledger") == 0
    assert wh.count("void_archive") == 0

    # 走字席：名额仍锁，不得退回
    quota_after = rates_svc.quota_snapshot(rate_no)
    assert quota_after["totals"] == {"locked": 1, "returned": 0}
    lock = wh.conn().execute(
        "SELECT state, void_id FROM walk_quota_lock WHERE cert_id=?", (cert_id,)
    ).fetchone()
    assert lock["state"] == "locked" and lock["void_id"] is None

    # 温补席：联读不得把该链读作废空
    vv = temps_svc.void_view()
    row = next(r for r in vv["items"] if r["temp_no"] == chain["keys"]["temp_no"])
    assert row["voided"] is False
    assert row["read_state"] == "有效"

    # 签发列表 / 复核附页 / 原因进度 同拒：列表里仍是亮签，附页无本签记录
    st, lst = _http_json(wh, "GET", "/api/certs", token=token)
    assert st == 200
    row = next(r for r in lst["items"] if r["id"] == cert_id)
    assert row["seal_state"] == "亮" and row["status"] == "已签发"
    st, voids = _http_json(wh, "GET", "/api/certs/voids", token=token)
    assert st == 200 and voids["items"] == []

    detail = void_svc.void_detail(cert_id)
    assert detail["checklist"]["complete"] is False
    # 详情钉项：按本次作废草稿钉出缺复核或缺原因码（不落库）
    pin = void_svc.void_check(payload)
    assert set(pin["missing"]) == expect_missing
    assert set(detail["missing"]) == {"dual_review", "reason_code"}


def test_generic_status_flip_cannot_fake_void_seal(wh):
    """检定闸：绕过作废口直接把状态改成「已作废」必须被拒（封死半修通道）。"""
    chain = wh.chain("A-GATE")
    cert_id = chain["cert"]["id"]
    token = wh.login_token()

    st, data = _http_json(
        wh, "POST", f"/api/certs/{cert_id}/status", {"status": "已作废"}, token
    )
    assert st == 400, data
    assert "作废" in data["error"]

    row = certs_svc.get_item(cert_id)
    assert row["status"] == "已签发" and row["seal_state"] == "亮"
    assert wh.count("cert_void") == 0


def test_corrupt_half_void_seal_off_without_edge_is_detected_by_reconcile(wh):
    """失败测甲的脏态：签徽已灭而复核边空/原因码空，对账必须钉出且 ok=False。"""
    chain = wh.chain("A-DIRTY")
    cert_id = chain["cert"]["id"]
    # 直接制造历史半修脏数据（只熄签章徽）
    with wh.conn() as conn:
        conn.execute(
            "UPDATE final_cert SET status='已作废', seal_state='熄', void_state='已作废' WHERE id=?",
            (cert_id,),
        )
        conn.commit()

    rec = void_svc.reconcile()
    assert rec["ok"] is False
    bad = [it for it in rec["items"] if it["cert_id"] == cert_id]
    assert bad and bad[0]["ok"] is False
    joined = "|".join(bad[0]["mismatches"])
    assert "复核" in joined or "review" in joined.lower()
    assert "原因" in joined or "reason" in joined.lower()


def test_complete_void_commits_seal_review_reason_and_quota_in_one_tx(wh):
    """齐套作废：三写同事务落地，签熄、边落、码写、名额退回、温补读作废空。"""
    chain = wh.chain("A-OK")
    cert_id = chain["cert"]["id"]
    rate_no = chain["keys"]["rate_no"]
    temp_no = chain["keys"]["temp_no"]
    token = wh.login_token()
    payload = complete_void_payload()

    # 作废前温补联读为有效
    before_tv = temps_svc.void_view()
    assert next(r for r in before_tv["items"] if r["temp_no"] == temp_no)["voided"] is False

    st, data = _http_json(wh, "POST", f"/api/certs/{cert_id}/void", payload, token)
    assert st == 200, data
    assert data["ok"] is True and data["mode"] == "alpha"
    # 成功响应包内的名额汇总必须是本事务提交态（同一连接读到 locked→returned），
    # 防止响应体用新连接读到提交前旧态、出现「成功作废却报 locked=1」的假账。
    assert data["quota_totals"] == {"locked": 0, "returned": 1}, data.get("quota_totals")

    # 签章席：签徽熄灭、状态已作废
    cert = certs_svc.get_item(cert_id)
    assert cert["status"] == "已作废"
    assert cert["seal_state"] == "熄"
    assert cert["void_state"] == "已作废"

    # 同事务三写：作废主账 + 双人复核边 + 原因凭证，且跨表互链
    voids = void_svc.list_voids()
    assert len(voids) == 1
    v = voids[0]
    assert v["cert_id"] == cert_id
    assert v["reason_code"] == "VOID-QUAL"
    assert v["review"]["reviewer_a"] == "复核甲·沈"
    assert v["review"]["reviewer_b"] == "复核乙·陆"
    assert v["review"]["edge_kind"] == "双人复核"
    assert v["reason"]["reason_code"] == "VOID-QUAL"
    assert v["reason"]["voucher_no"]
    assert v["review"]["id"] == v["review_id"]
    assert v["reason"]["id"] == v["reason_voucher_id"]

    assert wh.count("cert_void") == 1
    assert wh.count("cert_void_review") == 1
    assert wh.count("cert_void_reason") == 1

    # 作废计数涨 1
    summary = certs_svc.summarize()
    assert summary["void_count"] == 1
    assert summary["seal_extinguished"] == 1

    # 走字席：名额恰好退回一次
    q = rates_svc.quota_snapshot(rate_no)
    assert q["totals"] == {"locked": 0, "returned": 1}
    lock = wh.conn().execute(
        "SELECT state, void_id FROM walk_quota_lock WHERE cert_id=?", (cert_id,)
    ).fetchone()
    assert lock["state"] == "returned" and lock["void_id"] == v["id"]

    # 温补席：沿 rate_run.bal_no 联到 temp_comp，读作废空
    tv = temps_svc.void_view()
    trow = next(r for r in tv["items"] if r["temp_no"] == temp_no)
    assert trow["voided"] is True
    assert trow["read_state"] == "作废空"

    # 复核附页 / 原因进度 HTTP 同账
    st, board = _http_json(wh, "GET", "/api/certs/voids", token=token)
    assert st == 200 and board["total"] == 1
    assert board["items"][0]["reason"]["reason_code"] == "VOID-QUAL"

    st, rec = _http_json(wh, "GET", "/api/certs/void-reconcile", token=token)
    assert st == 200 and rec["ok"] is True, rec

    # 审计留痕
    audits = wh.conn().execute(
        "SELECT action, detail FROM audit_log WHERE table_name='final_cert' AND row_id=? ORDER BY id",
        (cert_id,),
    ).fetchall()
    assert any("void" in (a["action"] or "") or "作废" in (a["detail"] or "") for a in audits)


def test_sequential_duplicate_void_conflicts_and_does_not_double_release(wh):
    """同一签第二次作废：冲突拒绝，主账仍 1 条，名额只退回一次。"""
    chain = wh.chain("A-DUP")
    cert_id = chain["cert"]["id"]
    rate_no = chain["keys"]["rate_no"]
    payload = complete_void_payload()

    void_svc.void_cert(cert_id, payload, actor="dispatcher")
    with pytest.raises(void_svc.VoidConflict):
        void_svc.void_cert(cert_id, complete_void_payload(reason_text="第二次"), actor="dispatcher")

    assert wh.count("cert_void") == 1
    assert wh.count("cert_void_review") == 1
    assert rates_svc.quota_snapshot(rate_no)["totals"] == {"locked": 0, "returned": 1}

    token = wh.login_token()
    st, data = _http_json(wh, "POST", f"/api/certs/{cert_id}/void", payload, token)
    assert st == 409 and data["code"] == "VOID_CONFLICT"
