#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""watchhair-11 · void2 真实 HTTP 端到端总验脚本。

在运行中的服务上把任务卡的全部 UI/契约路径跑一遍并逐项判定：
  A. 甲案缺复核/原因 → 400 VOID_INCOMPLETE，签不熄、void_count 不增、名额仍锁、温补有效；
  B. 甲案齐套 → 200 mode=alpha，同事务三写、名额退回、温补「作废空」、对账平；
  C. 乙案残作废（缺件意图）→ 400 带 archive_no，残账归档、旁路凭证悬空、名额仍锁
     （beta 失败测：rates 不得把残作废当名额退回）；
  D. 乙案齐套意图 → 先冻结（签亮/额锁）→ promote 升正 → 三席改读作废集合；重复升正幂等；
  E. 双端并发同一签 → 恰好 [200,409]；
  F. 只读账号 observer 写作废 → 403。
纯标准库；退出码 0 = 全部判定通过。建议配合 scripts/void2_crosscheck.py 直连库复核。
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


def call(base, method, path, token=None, body=None, timeout=45):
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
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            try:
                return r.status, json.loads(raw.decode("utf-8"))
            except Exception:
                return r.status, {"_raw": raw.decode("utf-8", "replace")}
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw.decode("utf-8"))
        except Exception:
            return e.code, {"_raw": raw.decode("utf-8", "replace")}
    except Exception as e:
        return -1, {"_error": repr(e)}


class E2E:
    def __init__(self, base):
        self.base = base
        self.fails = 0
        self.passes = 0
        self.tag = "E2E-" + time.strftime("%m%d%H%M%S") + "-" + secrets.token_hex(2)

    def check(self, name, ok, detail=""):
        if ok:
            self.passes += 1
            print(f"  [PASS] {name}")
        else:
            self.fails += 1
            print(f"  [FAIL] {name} — {detail}")

    def login(self, user, pw):
        st, d = call(self.base, "POST", "/api/login", body={"username": user, "password": pw})
        assert st == 200 and d.get("token"), f"登录 {user} 失败 {st} {d}"
        return d["token"]

    def chain(self, token, suffix):
        tag = f"{self.tag}-{suffix}"
        K = dict(move=f"MOVE-{tag}", hair=f"HAIR-{tag}", bal=f"BAL-{tag}", iso=f"ISO-{tag}",
                 pos=f"POS-{tag}", temp=f"TEMP-{tag}", rate=f"RATE-{tag}",
                 cert=f"CERT-{tag}", seal=f"SEAL-{tag}")
        steps = [
            ("/api/movements", {"move_no": K["move"], "caliber": "CALI-V2", "qty": 1.0, "status": "已完成"}),
            ("/api/hairs", {"hair_no": K["hair"], "move_no": K["move"], "spring_code": f"SPRI-{tag}", "status": "已完成"}),
            ("/api/balances", {"bal_no": K["bal"], "hair_no": K["hair"], "amp_deg": 280.0, "status": "已完成"}),
            ("/api/isochrons", {"iso_no": K["iso"], "bal_no": K["bal"], "delta_s": 0.5, "status": "已完成"}),
            ("/api/positions", {"pos_no": K["pos"], "bal_no": K["bal"], "pos_delta": 1.2, "status": "已完成"}),
            ("/api/temps", {"temp_no": K["temp"], "bal_no": K["bal"], "comp_ppm": 3.0, "status": "已完成"}),
            ("/api/rates", {"rate_no": K["rate"], "bal_no": K["bal"], "spd_s": 2.1, "status": "已完成"}),
            ("/api/certs", {"cert_no": K["cert"], "rate_no": K["rate"], "seal_code": K["seal"], "status": "已签发"}),
        ]
        cid = None
        for path, body in steps:
            st, d = call(self.base, "POST", path, token=token, body=body)
            if st != 200 or "item" not in d:
                raise AssertionError(f"造链 {path} 失败 {st} {d}")
            if path == "/api/certs":
                cid = d["item"]["id"]
        K["cert_id"] = cid
        return K

    def cert_row(self, token, cid):
        st, d = call(self.base, "GET", "/api/certs", token=token)
        return next(c for c in d["items"] if c["id"] == cid)

    def quota(self, token, rate_no):
        st, d = call(self.base, "GET", f"/api/rates/quota?rate_no={rate_no}", token=token)
        return d

    def temp_row(self, token, temp_no):
        st, d = call(self.base, "GET", "/api/temps/void-view", token=token)
        return next(r for r in d["items"] if r["temp_no"] == temp_no)

    def reconcile(self, token):
        st, d = call(self.base, "GET", "/api/certs/void-reconcile", token=token)
        return d

    def run(self):
        print("=" * 72)
        print(f"void2 端到端总验 · {self.base} · tag={self.tag}")
        print("=" * 72)
        tok = self.login("dispatcher", "watchhair")
        obs = self.login("observer", "watchhair")
        print("[login] dispatcher / observer 均登录成功")

        # F. 只读账号写口 403（先于业务，用任意 id）
        print("\n● F 鉴权：observer 作废必须 403")
        st, d = call(self.base, "POST", "/api/certs/999999/void", token=obs,
                     body={"reason_code": "VOID-QUAL", "reviewer_a": "甲", "reviewer_b": "乙"})
        self.check("observer POST void → 403", st == 403, f"status={st} d={d}")
        st, d = call(self.base, "POST", "/api/certs/void-intents", token=obs, body={})
        self.check("observer POST void-intents → 403", st == 403, f"status={st}")

        # A. 甲案缺件 → 整笔撤回
        print("\n● A 甲案缺复核+缺原因 → 400 整笔撤回")
        a = self.chain(tok, "A")
        bad = {"reason_code": "", "reason_text": "不全", "reviewer_a": "复核甲", "reviewer_b": ""}
        st, d = call(self.base, "POST", f"/api/certs/{a['cert_id']}/void", token=tok, body=bad)
        self.check("缺件作废 HTTP 400 / VOID_INCOMPLETE", st == 400 and d.get("code") == "VOID_INCOMPLETE", f"{st} {d}")
        self.check("响应钉出 dual_review 与 reason_code",
                    set(d.get("missing") or []) == {"dual_review", "reason_code"}, f"missing={d.get('missing')} labels={d.get('missing_labels')}")
        c = self.cert_row(tok, a["cert_id"])
        self.check("签徽未熄、状态仍已签发、void_state 正常",
                    c["seal_state"] == "亮" and c["status"] == "已签发" and c.get("void_state") == "正常", f"cert={c}")
        q = self.quota(tok, a["rate"])
        self.check("名额仍 locked=1/returned=0", q["totals"] == {"locked": 1, "returned": 0}, f"{q['totals']}")
        t = self.temp_row(tok, a["temp"])
        self.check("温补仍读有效（非作废空）", t["read_state"] == "有效" and t["voided"] is False, f"{t.get('read_state')}")
        st, det = call(self.base, "GET", f"/api/certs/void-detail?cert_id={a['cert_id']}", token=tok)
        self.check("详情钉项 checklist.complete=False 且缺两项",
                    det["checklist"]["complete"] is False and det["checklist"]["dual_review"] is False
                    and det["checklist"]["reason_code"] is False, f"{det.get('checklist')}")

        # B. 甲案齐套 → 三写成立
        print("\n● B 甲案齐套 → 同事务三写 + 三席切换")
        good = {"reason_code": "VOID-QUAL", "reason_text": "E2E 质量缺陷",
                "reviewer_a": "复核甲·沈", "reviewer_b": "复核乙·陆"}
        st, d = call(self.base, "POST", f"/api/certs/{a['cert_id']}/void", token=tok, body=good)
        self.check("齐套作废 HTTP 200 / ok / mode=alpha",
                    st == 200 and d.get("ok") is True and d.get("mode") == "alpha", f"{st} {d}")
        self.check("甲案响应包名额汇总为提交后态 locked=0/returned=1",
                    d.get("quota_totals") == {"locked": 0, "returned": 1}, f"quota_totals={d.get('quota_totals')}")
        st, vs = call(self.base, "GET", "/api/certs/voids", token=tok)
        v = next((x for x in vs["items"] if x["cert_id"] == a["cert_id"]), None)
        self.check("附页恰 1 笔且复核边/原因码嵌套齐",
                    v is not None and v["review"]["reviewer_a"] != v["review"]["reviewer_b"]
                    and v["reason"]["reason_code"] == "VOID-QUAL"
                    and v["review"]["void_id"] == v["id"] and v["reason"]["void_id"] == v["id"],
                    f"v={v}")
        c = self.cert_row(tok, a["cert_id"])
        self.check("签章席：已作废/熄/已作废",
                    c["status"] == "已作废" and c["seal_state"] == "熄" and c["void_state"] == "已作废", f"{c}")
        q = self.quota(tok, a["rate"])
        self.check("走字席：名额退回 locked=0/returned=1 且链 void_id",
                    q["totals"] == {"locked": 0, "returned": 1}
                    and next(r for r in q["items"] if r["cert_id"] == a["cert_id"])["quota_void_id"] == v["id"],
                    f"{q['totals']}")
        t = self.temp_row(tok, a["temp"])
        self.check("温补席：读作废空", t["read_state"] == "作废空" and t["voided"] is True, f"{t.get('read_state')}")
        rec = self.reconcile(tok)
        self.check("跨表对账 ok=true", rec["ok"] is True, f"counts={rec['counts']} bad={[i for i in rec['items'] if not i['ok']]}")

        # C. 乙案残作废 → 归档 + 名额不退回
        print("\n● C 乙案残作废 → 沉账归档，正式集合不动、名额仍锁")
        cchain = self.chain(tok, "C")
        badc = {"cert_id": cchain["cert_id"], "reason_code": "", "reviewer_a": "复核甲", "reviewer_b": ""}
        st, d = call(self.base, "POST", "/api/certs/void-intents", token=tok, body=badc)
        self.check("残意图 HTTP 400 且带 archive_no/intent_no",
                    st == 400 and d.get("code") == "VOID_INCOMPLETE" and d.get("archive_no") and d.get("intent_no"),
                    f"{st} {d}")
        st, arc = call(self.base, "GET", "/api/certs/void-archive", token=tok)
        ar = next((x for x in arc["items"] if x["cert_id"] == cchain["cert_id"]), None)
        self.check("只读归档含该残作废且 missing_zh 点出复核/原因",
                    ar is not None and ("复核" in ar.get("missing_zh", "") or "原因" in ar.get("missing_zh", "")),
                    f"ar={ar}")
        st, iv = call(self.base, "GET", "/api/certs/void-intents", token=tok)
        ivrow = next((x for x in iv["items"] if x["cert_id"] == cchain["cert_id"]), None)
        self.check("意图账册状态 archived", ivrow is not None and ivrow["state"] == "archived", f"{ivrow}")
        c = self.cert_row(tok, cchain["cert_id"])
        self.check("残作废签仍亮/已签发/正常", c["seal_state"] == "亮" and c["status"] == "已签发" and c["void_state"] == "正常", f"{c}")
        q = self.quota(tok, cchain["rate"])
        self.check("★beta 失败测：残作废后名额仍 locked=1/returned=0（未被当退回）",
                    q["totals"] == {"locked": 1, "returned": 0}, f"{q['totals']}")
        t = self.temp_row(tok, cchain["temp"])
        self.check("温补仍有效", t["read_state"] == "有效", f"{t.get('read_state')}")
        st, d = call(self.base, "POST", "/api/certs/void-archive", token=tok, body={})
        self.check("归档无写口 POST /api/certs/void-archive → 404", st == 404, f"status={st}")
        st, d = call(self.base, "POST", f"/api/certs/void-intents/{ivrow['intent_no']}/promote", token=tok, body={})
        self.check("残归档意图禁止升正 → 409", st == 409 and d.get("code") == "VOID_CONFLICT", f"{st} {d}")

        # D. 乙案齐套 → 冻结 → 升正 → 读集切换 + 幂等
        print("\n● D 乙案齐套意图 → 冻结 → 升正 → 三席改读 + 幂等")
        dchain = self.chain(tok, "D")
        payload = {"cert_id": dchain["cert_id"], **good}
        st, d = call(self.base, "POST", "/api/certs/void-intents", token=tok, body=payload)
        self.check("齐套意图 200 promoted=false", st == 200 and d.get("ok") and d.get("promoted") is False
                    and d["intent"]["state"] == "pending" and d["intent"]["freeze_token"], f"{st} {d}")
        intent_no = d["intent"]["intent_no"]
        c = self.cert_row(tok, dchain["cert_id"])
        self.check("冻结期：签仍亮但 void_state=冻结待升正",
                    c["seal_state"] == "亮" and c["void_state"] == "冻结待升正", f"{c}")
        q = self.quota(tok, dchain["rate"])
        self.check("冻结期名额仍 locked=1", q["totals"] == {"locked": 1, "returned": 0}, f"{q['totals']}")
        t = self.temp_row(tok, dchain["temp"])
        self.check("冻结期温补仍有效", t["read_state"] == "有效", f"{t.get('read_state')}")
        st, p = call(self.base, "POST", f"/api/certs/void-intents/{intent_no}/promote", token=tok, body={})
        self.check("升正 200 mode=beta promoted=true",
                    st == 200 and p.get("ok") and p.get("mode") == "beta" and p.get("promoted") is True, f"{st} {p}")
        self.check("升正响应包名额汇总为提交后态 locked=0/returned=1",
                    p.get("quota_totals") == {"locked": 0, "returned": 1}, f"quota_totals={p.get('quota_totals')}")
        c = self.cert_row(tok, dchain["cert_id"])
        self.check("升正后签章席读作废集合（熄/已作废/已作废）",
                    c["seal_state"] == "熄" and c["status"] == "已作废" and c["void_state"] == "已作废", f"{c}")
        q = self.quota(tok, dchain["rate"])
        self.check("升正后走字改读：名额 returned=1", q["totals"] == {"locked": 0, "returned": 1}, f"{q['totals']}")
        t = self.temp_row(tok, dchain["temp"])
        self.check("升正后温补读作废空", t["read_state"] == "作废空", f"{t.get('read_state')}")
        st, p2 = call(self.base, "POST", f"/api/certs/void-intents/{intent_no}/promote", token=tok, body={})
        self.check("重复升正幂等（同一 void，不产生第二笔）",
                    st == 200 and p2.get("idempotent") is True and p2["void"]["id"] == p["void"]["id"], f"{st} {p2}")
        rec = self.reconcile(tok)
        # 此时正式作废恰 2 笔：A 链（B 段甲案齐套）+ D 链（乙案升正）；
        # A 段缺件被整笔撤回、C 链残作废只进归档，均不产生正式主账。
        self.check("D 后对账 ok=true 且 formal_voids=2 / returned=2 / C 残链仍 locked=1",
                    rec["ok"] is True and rec["counts"]["formal_voids"] == 2
                    and rec["counts"]["review_edges"] == 2 and rec["counts"]["reason_vouchers"] == 2
                    and rec["counts"]["quota_returned"] == 2 and rec["counts"]["quota_locked"] == 1
                    and rec["counts"]["intents_archived"] == 1,
                    f"ok={rec['ok']} counts={rec['counts']} bad={[i for i in rec['items'] if not i['ok']]}")

        # E. 并发双端
        print("\n● E 双端并发同一签 → 恰一路落账")
        echain = self.chain(tok, "E")
        barrier = threading.Barrier(2)
        out = []
        lk = threading.Lock()

        def fire(side):
            barrier.wait(15)
            st, d = call(self.base, "POST", f"/api/certs/{echain['cert_id']}/void", token=tok,
                          body={**good, "reason_text": f"E2E 并发 {self.tag} {side}"})
            with lk:
                out.append((st, d))

        ths = [threading.Thread(target=fire, args=(s,)) for s in ("A", "B")]
        for t in ths: t.start()
        for t in ths: t.join(60)
        statuses = sorted(s for s, _ in out)
        self.check("并发状态码恰为 [200,409]", statuses == [200, 409], f"statuses={statuses} out={out}")
        self.check("落败路 code=VOID_CONFLICT",
                    any(s == 409 and d.get("code") == "VOID_CONFLICT" for s, d in out), f"{out}")
        q = self.quota(tok, echain["rate"])
        self.check("并发后该签名额恰好退回 1 笔", q["totals"] == {"locked": 0, "returned": 1}, f"{q['totals']}")

        print("\n" + "=" * 72)
        print(f"[RESULT] E2E 通过 {self.passes} 项 / 失败 {self.fails} 项")
        return 0 if self.fails == 0 else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=os.environ.get("WATCHHAIR_BASE_URL", "http://127.0.0.1:14300"))
    args = ap.parse_args()
    try:
        return E2E(args.base_url).run()
    except AssertionError as e:
        print(f"[FATAL] 前置条件失败: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
