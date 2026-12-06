# -*- coding: utf-8 -*-
import os
from pathlib import Path

def test_gate_board(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHHAIR_DATA", str(tmp_path))
    monkeypatch.setenv("LAB_FRONTEND", str(Path(__file__).resolve().parents[1] / "frontend"))
    from seed import seed_data
    seed_data()
    from services import hair_gate
    b = hair_gate.board()
    assert "triage" in b
    assert b.get("title")
