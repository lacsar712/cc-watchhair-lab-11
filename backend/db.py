# -*- coding: utf-8 -*-
from __future__ import annotations
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DATA = Path(os.environ.get("WATCHHAIR_DATA") or "/data")
DB_PATH = DATA / "watchhair.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS movement_in(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  move_no TEXT NOT NULL,
  caliber TEXT NOT NULL,
  qty REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS hairspring_pick(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  hair_no TEXT NOT NULL,
  move_no TEXT NOT NULL,
  spring_code TEXT NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS balance_fit(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  bal_no TEXT NOT NULL,
  hair_no TEXT NOT NULL,
  amp_deg REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS isochron_test(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  iso_no TEXT NOT NULL,
  bal_no TEXT NOT NULL,
  delta_s REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS position_test(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pos_no TEXT NOT NULL,
  bal_no TEXT NOT NULL,
  pos_delta REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS temp_comp(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  temp_no TEXT NOT NULL,
  bal_no TEXT NOT NULL,
  comp_ppm REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS rate_run(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  rate_no TEXT NOT NULL,
  bal_no TEXT NOT NULL,
  spd_s REAL NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS final_cert(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cert_no TEXT NOT NULL,
  rate_no TEXT NOT NULL,
  seal_code TEXT NOT NULL,
  status TEXT NOT NULL,
  note TEXT,
  actor TEXT,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password TEXT NOT NULL,
  role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  table_name TEXT, row_id INTEGER, action TEXT, detail TEXT, actor TEXT, created_at TEXT
);
-- ===== watchhair-11 void2：作废同事务三写 / 乙案账册 / 名额锁 =====
CREATE TABLE IF NOT EXISTS cert_void(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  void_no TEXT NOT NULL UNIQUE,
  cert_id INTEGER NOT NULL UNIQUE,
  cert_no TEXT NOT NULL DEFAULT '',
  rate_no TEXT DEFAULT '',
  intent_no TEXT,
  mode TEXT NOT NULL DEFAULT 'alpha',
  state TEXT NOT NULL DEFAULT 'committed',
  reason_code TEXT NOT NULL DEFAULT '',
  reason_text TEXT DEFAULT '',
  reviewer_a TEXT NOT NULL DEFAULT '',
  reviewer_b TEXT NOT NULL DEFAULT '',
  review_id INTEGER,
  reason_voucher_id INTEGER,
  quota_lock_id INTEGER,
  actor TEXT DEFAULT '',
  idem_key TEXT UNIQUE,
  created_at TEXT,
  committed_at TEXT
);
CREATE TABLE IF NOT EXISTS cert_void_review(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  void_id INTEGER,
  intent_no TEXT,
  cert_id INTEGER NOT NULL,
  reviewer_a TEXT NOT NULL DEFAULT '',
  reviewer_b TEXT NOT NULL DEFAULT '',
  edge_kind TEXT NOT NULL DEFAULT '双人复核',
  edge_token TEXT NOT NULL DEFAULT '',
  actor TEXT DEFAULT '',
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS cert_void_reason(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  void_id INTEGER,
  intent_no TEXT,
  cert_id INTEGER NOT NULL,
  reason_code TEXT NOT NULL DEFAULT '',
  reason_text TEXT DEFAULT '',
  voucher_no TEXT NOT NULL DEFAULT '',
  actor TEXT DEFAULT '',
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS void_intent_ledger(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  intent_no TEXT NOT NULL UNIQUE,
  cert_id INTEGER NOT NULL,
  cert_no TEXT DEFAULT '',
  rate_no TEXT DEFAULT '',
  reason_code TEXT DEFAULT '',
  reason_text TEXT DEFAULT '',
  reviewer_a TEXT DEFAULT '',
  reviewer_b TEXT DEFAULT '',
  payload_json TEXT DEFAULT '{}',
  state TEXT NOT NULL DEFAULT 'pending',
  freeze_token TEXT,
  void_id INTEGER,
  archive_id INTEGER,
  missing_json TEXT DEFAULT '[]',
  actor TEXT DEFAULT '',
  created_at TEXT,
  updated_at TEXT,
  promoted_at TEXT
);
CREATE TABLE IF NOT EXISTS void_archive(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  archive_no TEXT NOT NULL UNIQUE,
  intent_no TEXT,
  cert_id INTEGER NOT NULL,
  cert_no TEXT DEFAULT '',
  residual_kind TEXT NOT NULL DEFAULT '',
  missing_json TEXT DEFAULT '[]',
  missing_zh TEXT DEFAULT '',
  snapshot_json TEXT DEFAULT '{}',
  actor TEXT DEFAULT '',
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS walk_quota_lock(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  rate_no TEXT NOT NULL,
  cert_id INTEGER NOT NULL UNIQUE,
  cert_no TEXT DEFAULT '',
  state TEXT NOT NULL DEFAULT 'locked',
  void_id INTEGER,
  actor TEXT DEFAULT '',
  created_at TEXT,
  returned_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_void_review_cert ON cert_void_review(cert_id);
CREATE INDEX IF NOT EXISTS ix_void_reason_cert ON cert_void_reason(cert_id);
CREATE INDEX IF NOT EXISTS ix_intent_cert ON void_intent_ledger(cert_id);
CREATE INDEX IF NOT EXISTS ix_archive_cert ON void_archive(cert_id);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    # 两端争抢作废时，写锁等待而非立刻 database is locked
    conn.execute("PRAGMA busy_timeout=8000")
    return conn


def _migrate_columns(conn: sqlite3.Connection) -> None:
    """旧库 final_cert 补作废三态列（CREATE TABLE IF NOT EXISTS 不会改老表）。"""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(final_cert)").fetchall()}
    additions = [
        ("seal_state", "TEXT NOT NULL DEFAULT '亮'"),
        ("void_state", "TEXT NOT NULL DEFAULT '正常'"),
        ("freeze_token", "TEXT"),
    ]
    for name, decl in additions:
        if name not in cols:
            conn.execute(f"ALTER TABLE final_cert ADD COLUMN {name} {decl}")


def ensure_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        _migrate_columns(conn)
        conn.commit()


def audit(table: str, row_id: int, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log(table_name, row_id, action, detail, actor, created_at) VALUES (?,?,?,?,?,?)",
            (table, row_id, action, detail, actor, now_iso()),
        )
        conn.commit()
