# -*- coding: utf-8 -*-
import os
import tempfile
from pathlib import Path

def test_seed_nonempty(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHHAIR_DATA", str(tmp_path))
    monkeypatch.setenv("LAB_FRONTEND", str(Path(__file__).resolve().parents[1] / "frontend"))
    from seed import seed_data
    from db import connect
    seed_data()
    with connect() as conn:
        n = conn.execute("SELECT COUNT(*) AS c FROM movement_in").fetchone()["c"]
    assert n >= 1
