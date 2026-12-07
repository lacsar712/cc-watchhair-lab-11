# -*- coding: utf-8 -*-
"""watchhair-11 · void2 切口测试夹具。

约定：
- 每个用例拿到独立的 WATCHHAIR_DATA（tmp_path/data），并把 db 模块的
  DATA/DB_PATH 重绑到该目录，保证线程争用用例也只打同一套临时库。
- ``wh.chain(tag)`` 按主链八表造一条账实一致的在产链，末环为
  status=已签发、签章亮 的出厂检定签，并由 rates 席落一笔走字名额锁。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

# 收集期就可能有测试模块提前 import db；给一个可写的兜底数据目录，
# 真正的逐用例隔离由下面的 autouse 夹具重绑 db.DATA/DB_PATH 完成。
os.environ.setdefault("WATCHHAIR_DATA", "/dev/shm/wh-pytest-default")

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_db(tmp_path, monkeypatch):
    """每个用例独立 sqlite 目录；兼容基线测试在函数体内 setenv 后再导入的写法
    （db 模块可能已在收集期被新用例导入并绑定默认 /data）。"""
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("WATCHHAIR_DATA", str(data_dir))
    import db
    db.DATA = data_dir
    db.DB_PATH = data_dir / "watchhair.sqlite3"
    yield


class WH:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir

    def db(self):
        import db
        return db

    def conn(self):
        return self.db().connect()

    def login_token(self, username: str = "dispatcher", password: str = "watchhair") -> str:
        from auth import login
        token = login(username, password)
        assert token, "夹具登录失败"
        return token

    def http(self, method: str, path: str, body: dict | None = None, token: str | None = None):
        """直接走框架无关 handle（与 Tornado AllHandler 同一入口）。"""
        from http_core import handle
        headers = {"X-Watchhair-Token": token} if token else {}
        return handle(method, path, body or {}, {}, headers)

    def chain(self, tag: str, cert_status: str = "已签发") -> dict:
        """造一条主链；返回各环行与关键号。"""
        from services import movements_svc, hairs_svc, balances_svc, isochrons_svc
        from services import positions_svc, temps_svc, rates_svc, certs_svc

        move_no = f"MOVE-{tag}"
        hair_no = f"HAIR-{tag}"
        bal_no = f"BAL-{tag}"
        iso_no = f"ISO-{tag}"
        pos_no = f"POS-{tag}"
        temp_no = f"TEMP-{tag}"
        rate_no = f"RATE-{tag}"
        cert_no = f"CERT-{tag}"
        seal_code = f"SEAL-{tag}"

        movement = movements_svc.create_item(
            {"move_no": move_no, "caliber": "CALI-V2", "qty": 1.0,
             "status": "已完成", "note": f"void2-{tag}", "actor": "fixture"},
            "fixture",
        )
        hair = hairs_svc.create_item(
            {"hair_no": hair_no, "move_no": move_no, "spring_code": f"SPRI-{tag}",
             "status": "已完成", "note": f"void2-{tag}"},
            "fixture",
        )
        balance = balances_svc.create_item(
            {"bal_no": bal_no, "hair_no": hair_no, "amp_deg": 280.0,
             "status": "已完成", "note": f"void2-{tag}"},
            "fixture",
        )
        iso = isochrons_svc.create_item(
            {"iso_no": iso_no, "bal_no": bal_no, "delta_s": 0.5,
             "status": "已完成", "note": f"void2-{tag}"},
            "fixture",
        )
        pos = positions_svc.create_item(
            {"pos_no": pos_no, "bal_no": bal_no, "pos_delta": 1.2,
             "status": "已完成", "note": f"void2-{tag}"},
            "fixture",
        )
        temp = temps_svc.create_item(
            {"temp_no": temp_no, "bal_no": bal_no, "comp_ppm": 3.0,
             "status": "已完成", "note": f"void2-{tag}"},
            "fixture",
        )
        rate = rates_svc.create_item(
            {"rate_no": rate_no, "bal_no": bal_no, "spd_s": 2.1,
             "status": "已完成", "note": f"void2-{tag}"},
            "fixture",
        )
        cert = certs_svc.create_item(
            {"cert_no": cert_no, "rate_no": rate_no, "seal_code": seal_code,
             "status": cert_status, "note": f"void2-{tag}", "actor": "fixture"},
            "dispatcher",
        )
        return {
            "tag": tag,
            "movement": movement, "hair": hair, "balance": balance,
            "iso": iso, "position": pos, "temp": temp, "rate": rate, "cert": cert,
            "keys": {
                "move_no": move_no, "hair_no": hair_no, "bal_no": bal_no,
                "iso_no": iso_no, "pos_no": pos_no, "temp_no": temp_no,
                "rate_no": rate_no, "cert_no": cert_no, "seal_code": seal_code,
            },
        }

    def count(self, table: str, where: str = "", params: tuple = ()) -> int:
        sql = f"SELECT COUNT(*) AS c FROM {table}"
        if where:
            sql += f" WHERE {where}"
        with self.conn() as conn:
            return int(conn.execute(sql, params).fetchone()["c"])


@pytest.fixture
def wh(tmp_path, monkeypatch) -> WH:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("WATCHHAIR_DATA", str(data_dir))

    import db
    db.DATA = data_dir
    db.DB_PATH = data_dir / "watchhair.sqlite3"
    db.ensure_db()

    from auth import ensure_users
    ensure_users()
    from seed import seed_data
    seed_data()
    return WH(data_dir)


def complete_void_payload(**over) -> dict:
    """齐套作废载荷：双人复核边 + 原因码。"""
    body = {
        "reason_code": "VOID-QUAL",
        "reason_text": "复核确认质量缺陷，作废重签",
        "reviewer_a": "复核甲·沈",
        "reviewer_b": "复核乙·陆",
        "actor": "dispatcher",
    }
    body.update(over)
    return body
