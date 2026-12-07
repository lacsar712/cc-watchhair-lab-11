#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""watchhair-11 · 作废复核并发双请求脚本（双端脚本就位）。

对一个**正在运行的** watchhair 服务发起同一检定签的两路并发作废请求：
- 两路均带齐双人复核边（两个不同复核人）+ 作废原因码；
- 用 Barrier 同步后同时发出 POST /api/certs/<id>/void；
- 契约：恰好一路 200（作废成立，同事务三写 + 名额退回），
  另一路 409 VOID_CONFLICT（UNIQUE(cert_id) + 条件认领兜底）；
- 事后联查 /api/certs/voids、/api/rates/quota、/api/certs/void-reconcile
  核对账实：正式作废恰 1 笔、名额 locked=0/returned=1、对账 ok。

纯标准库；用法：
    python3 scripts/void_dual_request.py \
        --base-url http://127.0.0.1:14321 \
        [--username dispatcher] [--password watchhair] [--tag RACE-001]
也可用环境变量 WATCHHAIR_BASE_URL。退出码 0 = 双端并发契约成立。
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request


def parse_body(raw: bytes):
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return {"_raw": raw.decode("utf-8", "replace")}


def http_request(base: str, method: str, path: str, token: str | None = None,
                 body: dict | None = None, timeout: int = 30):
    url = base.rstrip("/") + path
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    if token:
        headers["X-Watchhair-Token"] = token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, parse_body(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, parse_body(exc.read())
    except Exception as exc:  # 连接拒绝等
        return -1, {"_error": repr(exc)}


def login(base: str, username: str, password: str) -> str:
    st, data = http_request(base, "POST", "/api/login",
                            body={"username": username, "password": password})
    if st != 200 or not data.get("token"):
        raise SystemExit(f"[FATAL] 登录失败 status={st} data={data}")
    print(f"[login] {username} 登录成功 role={data.get('user', {}).get('role')}")
    return data["token"]


def seed_chain(base: str, token: str, tag: str) -> dict:
    """沿主链八写造一条已签发签（与 tests/conftest.wh.chain 同序同载荷）。"""
    keys = {
        "move_no": f"MOVE-{tag}", "hair_no": f"HAIR-{tag}", "bal_no": f"BAL-{tag}",
        "iso_no": f"ISO-{tag}", "pos_no": f"POS-{tag}", "temp_no": f"TEMP-{tag}",
        "rate_no": f"RATE-{tag}", "cert_no": f"CERT-{tag}", "seal_code": f"SEAL-{tag}",
    }
    steps = [
        ("/api/movements", {"move_no": keys["move_no"], "caliber": "CALI-V2",
                            "qty": 1.0, "status": "已完成", "note": f"dual-{tag}"}),
        ("/api/hairs", {"hair_no": keys["hair_no"], "move_no": keys["move_no"],
                        "spring_code": f"SPRI-{tag}", "status": "已完成", "note": f"dual-{tag}"}),
        ("/api/balances", {"bal_no": keys["bal_no"], "hair_no": keys["hair_no"],
                           "amp_deg": 280.0, "status": "已完成", "note": f"dual-{tag}"}),
        ("/api/isochrons", {"iso_no": keys["iso_no"], "bal_no": keys["bal_no"],
                            "delta_s": 0.5, "status": "已完成", "note": f"dual-{tag}"}),
        ("/api/positions", {"pos_no": keys["pos_no"], "bal_no": keys["bal_no"],
                            "pos_delta": 1.2, "status": "已完成", "note": f"dual-{tag}"}),
        ("/api/temps", {"temp_no": keys["temp_no"], "bal_no": keys["bal_no"],
                        "comp_ppm": 3.0, "status": "已完成", "note": f"dual-{tag}"}),
        ("/api/rates", {"rate_no": keys["rate_no"], "bal_no": keys["bal_no"],
                        "spd_s": 2.1, "status": "已完成", "note": f"dual-{tag}"}),
        ("/api/certs", {"cert_no": keys["cert_no"], "rate_no": keys["rate_no"],
                        "seal_code": keys["seal_code"], "status": "已签发",
                        "note": f"dual-{tag}"}),
    ]
    cert_id = None
    for path, payload in steps:
        st, data = http_request(base, "POST", path, token=token, body=payload)
        if st != 200 or "item" not in data:
            raise SystemExit(f"[FATAL] 造链失败 {path} status={st} data={data}")
        if path == "/api/certs":
            cert_id = data["item"]["id"]
    print(f"[seed] 主链 {tag} 八环就位，cert_id={cert_id} cert_no={keys['cert_no']}")
    return {"cert_id": cert_id, **keys}


class Report:
    def __init__(self):
        self.lines: list[str] = []
        self.fails = 0

    def check(self, name: str, ok: bool, detail: str = ""):
        mark = "PASS" if ok else "FAIL"
        if not ok:
            self.fails += 1
        line = f"[{mark}] {name}" + (f" — {detail}" if detail else "")
        self.lines.append(line)
        print(line)

    def section(self, title: str):
        print("\n=== " + title + " ===")


def main() -> int:
    ap = argparse.ArgumentParser(description="watchhair-11 作废复核并发双请求脚本")
    ap.add_argument("--base-url", default=os.environ.get("WATCHHAIR_BASE_URL", "http://127.0.0.1:14300"))
    ap.add_argument("--username", default=os.environ.get("WATCHHAIR_USER", "dispatcher"))
    ap.add_argument("--password", default=os.environ.get("WATCHHAIR_PASS", "watchhair"))
    ap.add_argument("--tag", default="DUAL-" + time.strftime("%m%d%H%M%S") + "-" + secrets.token_hex(2))
    args = ap.parse_args()

    rep = Report()
    rep.section(f"目标服务 {args.base_url} · tag={args.tag}")
    token = login(args.base_url, args.username, args.password)
    chain = seed_chain(args.base_url, token, args.tag)
    cert_id = chain["cert_id"]

    # 并发前基线：签亮、名额锁 1
    st, certs = http_request(args.base_url, "GET", "/api/certs", token=token)
    cert = next((c for c in certs.get("items", []) if c["id"] == cert_id), None)
    rep.check("并发前检定签存在且签章亮", bool(cert) and cert.get("seal_state") == "亮"
              and cert.get("status") == "已签发",
              f"cert={None if cert is None else {k: cert.get(k) for k in ('id','status','seal_state','void_state')}}")
    st, q0 = http_request(args.base_url, "GET", f"/api/rates/quota?rate_no={chain['rate_no']}", token=token)
    rep.check("并发前走字名额 locked=1/returned=0",
              q0.get("totals") == {"locked": 1, "returned": 0}, f"totals={q0.get('totals')}")

    # 双端 Barrier 同步并发
    barrier = threading.Barrier(2)
    outcomes: list[tuple[str, int, dict]] = []
    olock = threading.Lock()

    def fire(side: str):
        payload = {
            "reason_code": "VOID-QUAL",
            "reason_text": f"并发双端复核作废 {args.tag} 端点{side} 同时刻",
            "reviewer_a": f"复核甲·沈({side})",
            "reviewer_b": f"复核乙·陆({side})",
        }
        barrier.wait(timeout=15)
        st, data = http_request(args.base_url, "POST", f"/api/certs/{cert_id}/void",
                                token=token, body=payload, timeout=45)
        with olock:
            outcomes.append((side, st, data))

    t1 = threading.Thread(target=fire, args=("A",), name="void-endpoint-A")
    t2 = threading.Thread(target=fire, args=("B",), name="void-endpoint-B")
    t0 = time.time()
    t1.start(); t2.start()
    t1.join(timeout=60); t2.join(timeout=60)
    elapsed = time.time() - t0
    rep.check("两个并发线程均在 60s 内返回", not t1.is_alive() and not t2.is_alive(),
              f"elapsed={elapsed:.2f}s alive=({t1.is_alive()},{t2.is_alive()})")

    rep.section("双端并发结果")
    for side, st, data in sorted(outcomes, key=lambda x: x[0]):
        print(f"  端点{side}: HTTP {st} code={data.get('code')} "
              f"void_no={(data.get('void') or {}).get('void_no') or data.get('void_no')} "
              f"error={data.get('error', '')}")
    statuses = sorted(st for _, st, _ in outcomes)
    rep.check("恰好一路 200、一路 409", statuses == [200, 409], f"statuses={statuses}")
    win = [o for o in outcomes if o[1] == 200]
    lose = [o for o in outcomes if o[1] == 409]
    rep.check("胜出路返回作废成立载荷", len(win) == 1 and win[0][2].get("ok") is True,
              f"winner={win[0][2] if win else None}")
    rep.check("胜出路响应包内名额汇总即提交后态 locked=0/returned=1",
              len(win) == 1 and win[0][2].get("quota_totals") == {"locked": 0, "returned": 1},
              f"quota_totals={win[0][2].get('quota_totals') if win else None}")
    rep.check("落败路返回 VOID_CONFLICT", len(lose) == 1 and lose[0][2].get("code") == "VOID_CONFLICT",
              f"loser={lose[0][2] if lose else None}")

    # 事后账实联查
    rep.section("事后三席联查")
    st, voids = http_request(args.base_url, "GET", "/api/certs/voids", token=token)
    mine = [v for v in voids.get("items", []) if v.get("cert_id") == cert_id]
    rep.check("正式作废主账恰 1 笔（无互相覆盖）", len(mine) == 1, f"count={len(mine)}")
    if mine:
        v = mine[0]
        rv, rs = v.get("review") or {}, v.get("reason") or {}
        rep.check("同事务复核边落账且双人不同",
                  bool(rv.get("reviewer_a")) and bool(rv.get("reviewer_b"))
                  and rv.get("reviewer_a") != rv.get("reviewer_b")
                  and rv.get("void_id") == v.get("id"),
                  f"review={rv.get('reviewer_a')}/{rv.get('reviewer_b')} void_id={rv.get('void_id')}")
        rep.check("同事务原因码凭证落账并链回",
                  bool(rs.get("reason_code")) and rs.get("void_id") == v.get("id"),
                  f"reason={rs.get('reason_code')} void_id={rs.get('void_id')}")
        st, certs2 = http_request(args.base_url, "GET", "/api/certs", token=token)
        c2 = next((c for c in certs2.get("items", []) if c["id"] == cert_id), None)
        rep.check("签章席：签已熄/状态已作废/void_state 已作废",
                  bool(c2) and c2.get("seal_state") == "熄" and c2.get("status") == "已作废"
                  and c2.get("void_state") == "已作废",
                  f"cert={None if c2 is None else {k: c2.get(k) for k in ('status','seal_state','void_state')}}")

    st, q = http_request(args.base_url, "GET", f"/api/rates/quota?rate_no={chain['rate_no']}", token=token)
    rep.check("走字席：名额在作废事务内退回 locked=0/returned=1",
              q.get("totals") == {"locked": 0, "returned": 1}, f"totals={q.get('totals')}")
    lock_row = next((r for r in q.get("items", []) if r.get("cert_id") == cert_id), None)
    rep.check("名额锁行 state=returned 且链回 void_id",
              bool(lock_row) and lock_row.get("quota_state") == "returned"
              and lock_row.get("quota_void_id") == (mine[0]["id"] if mine else None),
              f"lock={lock_row}")

    st, tv = http_request(args.base_url, "GET", "/api/temps/void-view", token=token)
    trow = next((r for r in tv.get("items", []) if r.get("temp_no") == chain["temp_no"]), None)
    rep.check("温补席：读作废空", bool(trow) and trow.get("voided") is True
              and trow.get("read_state") == "作废空", f"temp_row={trow}")

    st, rec = http_request(args.base_url, "GET", "/api/certs/void-reconcile", token=token)
    rep.check("跨表对账 reconcile.ok=true", rec.get("ok") is True,
              f"counts={rec.get('counts')} mismatches={[i for i in rec.get('items', []) if not i.get('ok')]}")

    print("\n" + "=" * 64)
    if rep.fails == 0:
        print(f"[RESULT] 双端并发契约成立：1×200 落账 / 1×409 冲突，三灯齐绿（tag={args.tag}）")
        return 0
    print(f"[RESULT] 双端并发脚本发现 {rep.fails} 项不符（tag={args.tag}）")
    return 1


if __name__ == "__main__":
    sys.exit(main())
