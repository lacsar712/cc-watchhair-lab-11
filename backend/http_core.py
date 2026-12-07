# -*- coding: utf-8 -*-
"""Framework-agnostic handlers; adapters translate Request/Response."""
from __future__ import annotations

import json
from importlib import import_module
from pathlib import Path
import os

from auth import ensure_users, login, user_of
from db import ensure_db
from seed import seed_data
from session_util import COOKIE, TOKEN_HDR, current_user, require_login, require_write
from services.policy import policy_bundle
from services import GATE_MOD

FRONTEND = Path(os.environ.get("LAB_FRONTEND") or str(Path(__file__).resolve().parents[1] / "frontend"))


def boot() -> None:
    ensure_users()
    ensure_db()
    seed_data()


def json_bytes(data, status: int = 200):
    return status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8"


def html_bytes(name: str):
    path = FRONTEND / name
    if not path.is_file():
        return 404, b"not found", "text/plain"
    return 200, path.read_text(encoding="utf-8").encode("utf-8"), "text/html; charset=utf-8"


def static_bytes(rel: str):
    base = FRONTEND.resolve()
    fp = (FRONTEND / rel).resolve()
    if not str(fp).startswith(str(base)) or not fp.is_file():
        return 404, b"not found", "text/plain"
    ctype = "application/octet-stream"
    if fp.suffix == ".css":
        ctype = "text/css; charset=utf-8"
    elif fp.suffix == ".js":
        ctype = "application/javascript; charset=utf-8"
    return 200, fp.read_bytes(), ctype


def handle(method: str, path: str, body: dict | None, cookies: dict, headers: dict, path_params: dict | None = None):
    """Return (status, body_bytes, content_type, set_cookie|None, del_cookie|None, redirect|None)."""
    class R:
        pass
    req = R()
    req.cookies = cookies or {}
    req.headers = headers or {}
    req.json_body = body or {}
    req.query = {}
    if "?" in path:
        path, qs = path.split("?", 1)
        for part in qs.split("&"):
            if "=" in part:
                k, v = part.split("=", 1)
                req.query[k] = v

    path_params = path_params or {}

    def _user():
        return current_user(req)

    if method == "GET" and path == "/login":
        st, b, ct = html_bytes("login.html")
        return st, b, ct, None, None, None
    if method == "GET" and path in ("/", ""):
        if not _user():
            return 302, b"", "text/plain", None, None, "/login"
        # first page
        from services import FIRST_PAGE
        st, b, ct = html_bytes(f"{FIRST_PAGE}.html")
        return st, b, ct, None, None, None
    if method == "GET" and path.endswith(".html"):
        if not _user():
            return 302, b"", "text/plain", None, None, "/login"
        st, b, ct = html_bytes(path.lstrip("/"))
        return st, b, ct, None, None, None
    if method == "GET" and path.startswith("/static/"):
        st, b, ct = static_bytes(path[len("/static/"):])
        return st, b, ct, None, None, None

    if method == "POST" and path == "/api/login":
        token = login(str((body or {}).get("username") or ""), str((body or {}).get("password") or ""))
        if not token:
            return json_bytes({"error": "用户名或密码错误"}, 401) + (None, None, None)
        st, b, ct = json_bytes({"ok": True, "user": user_of(token), "token": token})
        return st, b, ct, (COOKIE, token), None, None
    if method == "POST" and path == "/api/logout":
        st, b, ct = json_bytes({"ok": True})
        return st, b, ct, None, COOKIE, None
    if method == "GET" and path == "/api/me":
        try:
            u = require_login(req)
        except PermissionError:
            return json_bytes({"error": "未登录"}, 401) + (None, None, None)
        return json_bytes({"user": u}) + (None, None, None)
    if method == "GET" and path == "/api/policy":
        try:
            require_login(req)
        except PermissionError:
            return json_bytes({"error": "未登录"}, 401) + (None, None, None)
        return json_bytes(policy_bundle()) + (None, None, None)

    gate = import_module(f"services.{GATE_MOD}")
    if method == "GET" and path.startswith("/api/gate/snapshot"):
        try:
            require_login(req)
        except PermissionError:
            return json_bytes({"error": "未登录"}, 401) + (None, None, None)
        return json_bytes(gate.snapshot(req.query.get("ref") or req.query.get("batch_no") or "")) + (None, None, None)
    if method == "GET" and path == "/api/gate/triage":
        try:
            require_login(req)
        except PermissionError:
            return json_bytes({"error": "未登录"}, 401) + (None, None, None)
        return json_bytes(gate.triage()) + (None, None, None)
    if method == "GET" and path == "/api/gate/board":
        try:
            require_login(req)
        except PermissionError:
            return json_bytes({"error": "未登录"}, 401) + (None, None, None)
        return json_bytes(gate.board()) + (None, None, None)

    # ===== watchhair-11 void2：作废同事务写口 / 复核附页 / 原因进度 / 跨表对账 =====
    from services import void_svc
    from services import rates_svc as _rates_svc
    from services import temps_svc as _temps_svc

    def _auth_or_401():
        try:
            return require_login(req), None
        except PermissionError:
            return None, json_bytes({"error": "未登录"}, 401) + (None, None, None)

    def _write_or_403():
        try:
            return require_write(req), None
        except PermissionError as e:
            return None, json_bytes({"error": str(e)}, 403) + (None, None, None)

    def _void_error(exc: Exception):
        if isinstance(exc, void_svc.VoidIncomplete):
            return json_bytes({
                "error": str(exc), "code": exc.code,
                "missing": exc.missing, "missing_fields": exc.fields,
                "missing_labels": exc.labels,
                "intent_no": exc.refs.get("intent_no"),
                "archive_no": exc.refs.get("archive_no"),
            }, 400) + (None, None, None)
        if isinstance(exc, void_svc.VoidConflict):
            return json_bytes({"error": str(exc), "code": exc.code}, 409) + (None, None, None)
        if isinstance(exc, void_svc.VoidNotFound):
            return json_bytes({"error": str(exc), "code": exc.code}, 404) + (None, None, None)
        return json_bytes({"error": str(exc)}, 400) + (None, None, None)

    if method == "GET" and path == "/api/certs/voids":
        _u, _err = _auth_or_401()
        if _err:
            return _err
        items = void_svc.list_voids()
        return json_bytes({"items": items, "total": len(items)}) + (None, None, None)

    if method == "GET" and path == "/api/certs/void-intents":
        _u, _err = _auth_or_401()
        if _err:
            return _err
        items = void_svc.list_intents()
        return json_bytes({"items": items, "total": len(items)}) + (None, None, None)

    if method == "GET" and path == "/api/certs/void-archive":
        _u, _err = _auth_or_401()
        if _err:
            return _err
        items = void_svc.list_archive()
        return json_bytes({"items": items, "total": len(items)}) + (None, None, None)

    if method == "GET" and path == "/api/certs/void-reconcile":
        _u, _err = _auth_or_401()
        if _err:
            return _err
        return json_bytes(void_svc.reconcile()) + (None, None, None)

    if method == "GET" and path == "/api/certs/void-detail":
        _u, _err = _auth_or_401()
        if _err:
            return _err
        try:
            cert_id = int(req.query.get("cert_id") or 0)
        except Exception:
            return json_bytes({"error": "bad cert_id"}, 400) + (None, None, None)
        return json_bytes(void_svc.void_detail(cert_id)) + (None, None, None)

    if method == "GET" and path == "/api/rates/quota":
        _u, _err = _auth_or_401()
        if _err:
            return _err
        return json_bytes(_rates_svc.quota_snapshot(req.query.get("rate_no") or None)) + (None, None, None)

    if method == "GET" and path == "/api/temps/void-view":
        _u, _err = _auth_or_401()
        if _err:
            return _err
        return json_bytes(_temps_svc.void_view()) + (None, None, None)

    if method == "POST" and path == "/api/certs/void-intents":
        u, err = _write_or_403()
        if err:
            return err
        try:
            out = void_svc.submit_void_intent(body or {}, u["username"])
        except (void_svc.VoidError, ValueError) as e:
            return _void_error(e)
        return json_bytes(out) + (None, None, None)

    if method == "POST" and path.startswith("/api/certs/void-intents/") and path.endswith("/promote"):
        u, err = _write_or_403()
        if err:
            return err
        parts = path.strip("/").split("/")  # api/certs/void-intents/<intent_no>/promote
        intent_no = parts[3] if len(parts) >= 5 else ""
        try:
            out = void_svc.promote_intent(intent_no, u["username"])
        except (void_svc.VoidError, ValueError) as e:
            return _void_error(e)
        return json_bytes(out) + (None, None, None)

    if method == "POST" and path.startswith("/api/certs/") and path.endswith("/void"):
        u, err = _write_or_403()
        if err:
            return err
        parts = path.strip("/").split("/")  # api/certs/<cert_id>/void
        try:
            cert_id = int(parts[2])
        except Exception:
            return json_bytes({"error": "bad cert id"}, 400) + (None, None, None)
        try:
            out = void_svc.void_cert(cert_id, body or {}, u["username"])
        except (void_svc.VoidError, ValueError) as e:
            return _void_error(e)
        return json_bytes(out) + (None, None, None)

    from services import API_MAP
    for slug, modname in API_MAP.items():
        base = f"/api/{slug}"
        if path == base and method == "GET":
            try:
                require_login(req)
            except PermissionError:
                return json_bytes({"error": "未登录"}, 401) + (None, None, None)
            svc = import_module(f"services.{modname}")
            return json_bytes({"items": svc.list_items()}) + (None, None, None)
        if path == base + "/summary" and method == "GET":
            try:
                require_login(req)
            except PermissionError:
                return json_bytes({"error": "未登录"}, 401) + (None, None, None)
            svc = import_module(f"services.{modname}")
            return json_bytes(svc.summarize()) + (None, None, None)
        if path == base and method == "POST":
            try:
                u = require_write(req)
            except PermissionError as e:
                return json_bytes({"error": str(e)}, 403) + (None, None, None)
            svc = import_module(f"services.{modname}")
            try:
                item = svc.create_item(body or {}, u["username"])
            except ValueError as e:
                return json_bytes({"error": str(e)}, 400) + (None, None, None)
            return json_bytes({"item": item}) + (None, None, None)
        if path.startswith(base + "/") and path.endswith("/status") and method == "POST":
            try:
                u = require_write(req)
            except PermissionError as e:
                return json_bytes({"error": str(e)}, 403) + (None, None, None)
            parts = path.strip("/").split("/")
            # api/{slug}/{id}/status
            try:
                item_id = int(parts[2])
            except Exception:
                return json_bytes({"error": "bad id"}, 400) + (None, None, None)
            svc = import_module(f"services.{modname}")
            try:
                item = svc.update_status(item_id, str((body or {}).get("status") or ""), u["username"])
            except ValueError as e:
                return json_bytes({"error": str(e)}, 400) + (None, None, None)
            return json_bytes({"item": item}) + (None, None, None)

    return 404, b"not found", "text/plain", None, None, None
