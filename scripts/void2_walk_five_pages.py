#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""watchhair-11 · 五页走查脚本（出厂检定签 → 游丝选配 → 走时走字 → 温度补偿 → 位差测）。

对运行中的服务逐页 GET HTML（带登录 token 头），校验页面 200 与关键切口标记，
再联查各页依赖的 API（含 void2 三席读口与检定闸 /api/gate/triage）。
纯标准库；退出码 0 = 五页与全部联读口就位。

用法：python3 scripts/void2_walk_five_pages.py [--base-url http://127.0.0.1:14300]
"""
from __future__ import annotations

import argparse
import os
import sys
import urllib.error
import urllib.request
import json


def request(base: str, method: str, path: str, token: str | None = None,
            body: dict | None = None, raw: bool = False, timeout: int = 20):
    url = base.rstrip("/") + path
    headers = {"Accept": "*/*"}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    if token:
        headers["X-Watchhair-Token"] = token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = resp.read()
            if raw:
                return resp.status, payload.decode("utf-8", "replace")
            try:
                return resp.status, json.loads(payload.decode("utf-8"))
            except Exception:
                return resp.status, {"_raw": payload.decode("utf-8", "replace")}
    except urllib.error.HTTPError as exc:
        payload = exc.read()
        if raw:
            return exc.code, payload.decode("utf-8", "replace")
        try:
            return exc.code, json.loads(payload.decode("utf-8"))
        except Exception:
            return exc.code, {"_raw": payload.decode("utf-8", "replace")}
    except Exception as exc:
        return -1, {"_error": repr(exc)}


class Walk:
    def __init__(self):
        self.fails = 0
        self.passes = 0

    def check(self, name: str, ok: bool, detail: str = ""):
        if ok:
            self.passes += 1
            print(f"  [PASS] {name}")
        else:
            self.fails += 1
            print(f"  [FAIL] {name} — {detail}")

    def page(self, base, token, path, title_markers):
        print(f"\n● 页面 {path}")
        st, html_text = request(base, "GET", path, token=token, raw=True)
        self.check(f"GET {path} 200", st == 200, f"status={st}")
        if st != 200:
            return
        for marker in title_markers:
            self.check(f"页面标记含「{marker}」", marker in html_text, "未找到标记")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=os.environ.get("WATCHHAIR_BASE_URL", "http://127.0.0.1:14300"))
    ap.add_argument("--username", default="dispatcher")
    ap.add_argument("--password", default="watchhair")
    args = ap.parse_args()
    base = args.base_url
    w = Walk()
    print(f"watchhair-11 五页走查 · {base}")

    st, data = request(base, "POST", "/api/login", body={"username": args.username, "password": args.password})
    if st != 200 or not data.get("token"):
        print(f"[FATAL] 登录失败 status={st} data={data}")
        return 2
    token = data["token"]
    print(f"[login] {args.username} ({data.get('user', {}).get('role')})")

    # 1) 严格按任务卡顺序走五页
    w.page(base, token, "/certs.html",
           ["出厂检定签", "作废写口", "双人复核", "原因码", "void-cert-select",
            "void-list", "intent-list", "archive-list", "reconcile-box"])
    w.page(base, token, "/hairs.html", ["游丝选配"])
    w.page(base, token, "/rates.html", ["走时走字", "走字名额账", "quota-box"])
    w.page(base, token, "/temps.html", ["温度补偿", "温补作废联读", "voidview-box"])
    w.page(base, token, "/positions.html", ["位差测"])

    # 静态资源（新脚本/样式必须被服务到）
    print("\n● 静态资源")
    for path, markers in [
        ("/static/js/common.js", ["window.WH"]),
        ("/static/js/pages/certs.js", ["void-cert-select", "/api/certs/void"]),
        ("/static/js/pages/rates.js", ["/api/rates/quota", "quota-box"]),
        ("/static/js/pages/temps.js", ["/api/temps/void-view", "voidview-box"]),
        ("/static/css/watchhair.css", ["seal-badge", "void-pin"]),
    ]:
        st, text = request(base, "GET", path, token=token, raw=True)
        w.check(f"GET {path} 200", st == 200, f"status={st}")
        for m in markers:
            w.check(f"{path} 含「{m}」", m in text, "资源内容缺失")

    # 2) 八工序列表 + 汇总
    print("\n● 八工序 API")
    slugs = ["movements", "hairs", "balances", "isochrons", "positions", "temps", "rates", "certs"]
    for slug in slugs:
        st, data = request(base, "GET", f"/api/{slug}", token=token)
        w.check(f"GET /api/{slug} 200 且含 items", st == 200 and isinstance(data.get("items"), list),
                f"status={st} data={str(data)[:160]}")
        st, sumdata = request(base, "GET", f"/api/{slug}/summary", token=token)
        w.check(f"GET /api/{slug}/summary 200", st == 200 and isinstance(sumdata, dict),
                f"status={st}")

    # 3) 检定闸（rules 修复后 triage/board 必须 200）
    print("\n● 检定闸 / 联读")
    for path in ["/api/gate/triage", "/api/gate/board", "/api/gate/snapshot"]:
        st, data = request(base, "GET", path, token=token)
        w.check(f"GET {path} 200", st == 200, f"status={st} data={str(data)[:160]}")

    # 4) void2 三席读口
    print("\n● void2 作废三灯读口")
    st, q = request(base, "GET", "/api/rates/quota", token=token)
    w.check("GET /api/rates/quota totals 恰含 locked/returned",
             st == 200 and set((q.get("totals") or {}).keys()) == {"locked", "returned"},
             f"status={st} totals={q.get('totals')}")
    st, tv = request(base, "GET", "/api/temps/void-view", token=token)
    w.check("GET /api/temps/void-view 含 items/voided_count",
            st == 200 and isinstance(tv.get("items"), list) and "voided_count" in tv,
            f"status={st}")
    for path in ["/api/certs/voids", "/api/certs/void-intents", "/api/certs/void-archive"]:
        st, data = request(base, "GET", path, token=token)
        w.check(f"GET {path} 200 且含 items/total",
                st == 200 and isinstance(data.get("items"), list) and "total" in data,
                f"status={st}")
    st, rec = request(base, "GET", "/api/certs/void-reconcile", token=token)
    w.check("GET /api/certs/void-reconcile 200 且含 ok/counts/items",
            st == 200 and "ok" in rec and "counts" in rec and "items" in rec,
            f"status={st}")

    # 5) 未登录访问页面应被重定向到 /login（urllib 会跟随，最终拿到登录页）
    print("\n● 鉴权边界")
    st, text = request(base, "GET", "/certs.html", raw=True)
    w.check("无 token 访问 certs.html 落到登录页（含登录表单/标题）",
            st == 200 and ("login" in text.lower() or "登录" in text), f"status={st}")

    print("\n" + "=" * 64)
    print(f"[RESULT] 走查 {w.passes} 项通过 / {w.fails} 项失败")
    return 0 if w.fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
