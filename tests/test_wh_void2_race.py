# -*- coding: utf-8 -*-
"""watchhair-11 · void2 · 争用（race）：两端争抢同一签作废。

契约：
- 两个端（线程 / HTTP 双请求）同时对同一检定签发起齐套作废；
- 最多一路落成：恰好 1 成功、1 冲突（409 / VoidConflict）；
- 不得互相覆盖：cert_void / 复核边 / 原因码各 1 行，签只熄一次，
  名额只退回一次；
- 重复跑多轮以压出时序窗口。
"""
from __future__ import annotations

import json
import threading

import pytest

from conftest import complete_void_payload
from services import certs_svc, rates_svc, void_svc


def _http_json(wh, method, path, body=None, token=None):
    st, raw, _ct, _setc, _delc, _redir = wh.http(method, path, body, token)
    return st, json.loads(raw.decode("utf-8"))


def _run_service_race(wh, tag: str, rounds: int = 3):
    """每一轮：同一签两个线程屏障齐发，返回每轮结果摘要。"""
    summaries = []
    for r in range(rounds):
        chain = wh.chain(f"R-{tag}-{r}")
        cert_id = chain["cert"]["id"]
        rate_no = chain["keys"]["rate_no"]
        barrier = threading.Barrier(2)
        outcomes: list[dict] = []
        errors: list[BaseException] = []
        lock = threading.Lock()

        def worker(side: str):
            barrier.wait()
            try:
                out = void_svc.void_cert(
                    cert_id,
                    complete_void_payload(reason_text=f"race-{tag}-{r}-{side}"),
                    actor=f"端{side}",
                )
                with lock:
                    outcomes.append({"side": side, "void_no": out["void"]["void_no"]})
            except BaseException as exc:  # 记录一切，稍后分类
                with lock:
                    errors.append(exc)

        t1 = threading.Thread(target=worker, args=("甲端",))
        t2 = threading.Thread(target=worker, args=("乙端",))
        t1.start(); t2.start()
        t1.join(timeout=30); t2.join(timeout=30)
        assert not t1.is_alive() and not t2.is_alive(), "并发线程超时未结束"

        summaries.append({
            "cert_id": cert_id, "rate_no": rate_no,
            "outcomes": outcomes, "errors": errors,
        })
    return summaries


def test_concurrent_service_voids_exactly_one_lands_each_round(wh):
    """服务层双线程争用：每轮恰好一路成功、另一路 VoidConflict，无覆盖。"""
    rounds = _run_service_race(wh, "SVC", rounds=4)
    for idx, s in enumerate(rounds):
        assert len(s["outcomes"]) == 1, (idx, s["outcomes"], s["errors"])
        assert len(s["errors"]) == 1, (idx, s["errors"])
        assert isinstance(s["errors"][0], void_svc.VoidConflict), repr(s["errors"][0])

        cid = s["cert_id"]
        # 三表各一行 —— 两端互相覆盖 / 双写都会在这里暴露
        assert wh.count("cert_void", "cert_id=?", (cid,)) == 1
        assert wh.count("cert_void_review", "cert_id=?", (cid,)) == 1
        assert wh.count("cert_void_reason", "cert_id=?", (cid,)) == 1
        cert = certs_svc.get_item(cid)
        assert cert["status"] == "已作废" and cert["seal_state"] == "熄"
        q = rates_svc.quota_snapshot(s["rate_no"])
        assert q["totals"] == {"locked": 0, "returned": 1}, q
        rec = void_svc.reconcile()
        assert rec["ok"] is True, rec

    # 四轮合计 4 笔正式作废，互不串签
    assert wh.count("cert_void") == 4


def test_concurrent_http_dual_requests_one_200_one_409(wh):
    """HTTP 双请求（与 scripts/void_dual_request.py 同构）：状态码 200/409 各一。"""
    chain = wh.chain("R-HTTP")
    cert_id = chain["cert"]["id"]
    rate_no = chain["keys"]["rate_no"]
    token = wh.login_token()
    barrier = threading.Barrier(2)
    results: list[tuple[int, dict]] = []
    lock = threading.Lock()

    def worker(side: str):
        barrier.wait()
        st, data = _http_json(
            wh, "POST", f"/api/certs/{cert_id}/void",
            complete_void_payload(reason_text=f"http-race-{side}"), token,
        )
        with lock:
            results.append((st, data))

    threads = [threading.Thread(target=worker, args=(s,)) for s in ("A", "B")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert all(not t.is_alive() for t in threads)

    statuses = sorted(st for st, _ in results)
    assert statuses == [200, 409], results
    conflict = next(d for st, d in results if st == 409)
    assert conflict["code"] == "VOID_CONFLICT"
    ok = next(d for st, d in results if st == 200)
    assert ok["void"]["cert_id"] == cert_id

    assert wh.count("cert_void", "cert_id=?", (cert_id,)) == 1
    assert wh.count("cert_void_review", "cert_id=?", (cert_id,)) == 1
    assert wh.count("cert_void_reason", "cert_id=?", (cert_id,)) == 1
    assert rates_svc.quota_snapshot(rate_no)["totals"] == {"locked": 0, "returned": 1}


def test_race_with_incomplete_payload_both_rejected_and_nothing_lands(wh):
    """争用中若两端都缺要件：两路都 400，不得有任何一路借并发落账。"""
    chain = wh.chain("R-BAD")
    cert_id = chain["cert"]["id"]
    token = wh.login_token()
    barrier = threading.Barrier(2)
    results: list[int] = []
    lock = threading.Lock()

    def worker():
        barrier.wait()
        st, _ = _http_json(
            wh, "POST", f"/api/certs/{cert_id}/void",
            {"reason_code": "VOID-QUAL", "reviewer_a": "甲", "reviewer_b": ""}, token,
        )
        with lock:
            results.append(st)

    ts = [threading.Thread(target=worker) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=30)
    assert sorted(results) == [400, 400]
    assert wh.count("cert_void", "cert_id=?", (cert_id,)) == 0
    assert certs_svc.get_item(cert_id)["seal_state"] == "亮"
    assert rates_svc.quota_snapshot(chain["keys"]["rate_no"])["totals"] == {"locked": 1, "returned": 0}


def test_three_endpoints_race_at_most_one_wins(wh):
    """三端齐发同一签：恰好一路落成，其余冲突，计数恒为 1。"""
    chain = wh.chain("R-3WAY")
    cert_id = chain["cert"]["id"]
    barrier = threading.Barrier(3)
    outcomes: list[str] = []
    lock = threading.Lock()

    def worker(side: int):
        barrier.wait()
        try:
            void_svc.void_cert(cert_id, complete_void_payload(reason_text=f"3way-{side}"), actor=f"端{side}")
            with lock:
                outcomes.append("ok")
        except void_svc.VoidConflict:
            with lock:
                outcomes.append("conflict")

    ts = [threading.Thread(target=worker, args=(i,)) for i in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=30)
    assert sorted(outcomes) == ["conflict", "conflict", "ok"]
    assert wh.count("cert_void", "cert_id=?", (cert_id,)) == 1
    assert void_svc.reconcile()["ok"] is True
