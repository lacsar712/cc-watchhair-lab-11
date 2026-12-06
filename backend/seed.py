# -*- coding: utf-8 -*-
from __future__ import annotations
from db import connect, ensure_db, now_iso
from auth import ensure_users


def seed_data() -> None:
    ensure_users()
    ensure_db()
    with connect() as conn:
        # 任取第一业务表判断是否已有种子
        first = 'movement_in'
        n = conn.execute(f"SELECT COUNT(*) AS c FROM {first}").fetchone()["c"]
        if n:
            return
        conn.execute("INSERT INTO movement_in(move_no, caliber, qty, status, note, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ['MOVE-01', 'CALI-01', 11.0, '草稿', 'seed-movements', 'seeder', now_iso(), now_iso()])
        conn.execute("INSERT INTO hairspring_pick(hair_no, move_no, spring_code, status, note, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ['HAIR-02', 'MOVE-02', 'SPRI-02', '试配', 'seed-hairs', 'seeder', now_iso(), now_iso()])
        conn.execute("INSERT INTO balance_fit(bal_no, hair_no, amp_deg, status, note, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ['BAL_-03', 'HAIR-03', 13.0, '待校', 'seed-balances', 'seeder', now_iso(), now_iso()])
        conn.execute("INSERT INTO isochron_test(iso_no, bal_no, delta_s, status, note, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ['ISO_-04', 'BAL_-04', 14.0, '未测', 'seed-isochrons', 'seeder', now_iso(), now_iso()])
        conn.execute("INSERT INTO position_test(pos_no, bal_no, pos_delta, status, note, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ['POS_-05', 'BAL_-05', 15.0, '未稳', 'seed-positions', 'seeder', now_iso(), now_iso()])
        conn.execute("INSERT INTO temp_comp(temp_no, bal_no, comp_ppm, status, note, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ['TEMP-06', 'BAL_-06', 16.0, '未齐', 'seed-temps', 'seeder', now_iso(), now_iso()])
        conn.execute("INSERT INTO rate_run(rate_no, bal_no, spd_s, status, note, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ['RATE-07', 'BAL_-07', 17.0, '待走', 'seed-rates', 'seeder', now_iso(), now_iso()])
        conn.execute("INSERT INTO final_cert(cert_no, rate_no, seal_code, status, note, actor, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", ['CERT-08', 'RATE-08', 'SEAL-08', '草稿', 'seed-certs', 'seeder', now_iso(), now_iso()])
        conn.commit()
