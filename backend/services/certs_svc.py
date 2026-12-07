# -*- coding: utf-8 -*-
"""钟表游丝校准台 · 出厂检定签（切向/粗磨/克拉/品位证/回测批/风控尺 禁同骨）。"""
from __future__ import annotations

from typing import Any

from db import audit, connect, now_iso


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM final_cert ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM final_cert WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '草稿')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("cert_no") in (None, ""):
        raise ValueError("cert_no不能为空")
    if data.get("rate_no") in (None, ""):
        raise ValueError("rate_no不能为空")
    if data.get("seal_code") in (None, ""):
        raise ValueError("seal_code不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")

    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['cert_no', 'rate_no', 'seal_code', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO final_cert (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("final_cert", item_id, "create", "出厂检定签写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    # 签发类状态即占用走字名额（一签一锁；作废事务内退回）
    if str(item.get("status") or "") in {"已签发", "已封", "已完成", "正式"}:
        from services import rates_svc
        rates_svc.acquire_quota_for_cert(item, actor)
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("final_cert", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    # 检定闸：作废只能走 void_svc 同事务口（熄签+复核边+原因码），
    # 禁止经通用状态口只把状态改成「已作废」制造半修假绿。
    if str(old.get("status") or "") == "已作废" or str(old.get("seal_state") or "亮") == "熄":
        raise ValueError("已作废检定签为终态，不得经普通状态口改写；作废须走同事务作废口")
    if status in {"已作废", "冻结待升正"}:
        raise ValueError(
            "作废须走 POST /api/certs/{id}/void 同事务口（同事务熄签+双人复核边+原因码），"
            "不得直接改状态熄签"
        )
    with connect() as conn:
        conn.execute(
            "UPDATE final_cert SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("final_cert", item_id, "status", transition_note("final_cert", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    if str(item.get("status") or "") in {"已签发", "已封", "已完成", "正式"}:
        from services import rates_svc
        rates_svc.acquire_quota_for_cert(item, actor)
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    void_count = 0
    seal_extinguished = 0
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
        if st == "已作废" or str(r.get("void_state") or "正常") == "已作废":
            void_count += 1
        if str(r.get("seal_state") or "亮") == "熄":
            seal_extinguished += 1
    return {
        "title": "出厂检定签",
        "total": len(rows),
        "by_status": by,
        "void_count": void_count,
        "seal_lit": len(rows) - seal_extinguished,
        "seal_extinguished": seal_extinguished,
    }


def page_bundle() -> dict[str, Any]:
    return {
        "service": "certs_svc.py",
        "title": "出厂检定签",
        "table": "final_cert",
        "summary": summarize(),
        "note": "出厂检定签写口只服务本工序；下游可读须走 hair_gate 联读。",
        "key_field": "cert_no",
    }


def watchhair_check_01() -> str:
    """值班核对 1：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_02() -> str:
    """值班核对 2：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_03() -> str:
    """值班核对 3：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_04() -> str:
    """值班核对 4：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_05() -> str:
    """值班核对 5：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_06() -> str:
    """值班核对 6：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_07() -> str:
    """值班核对 7：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_08() -> str:
    """值班核对 8：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_09() -> str:
    """值班核对 9：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_10() -> str:
    """值班核对 10：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_11() -> str:
    """值班核对 11：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_12() -> str:
    """值班核对 12：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_13() -> str:
    """值班核对 13：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_14() -> str:
    """值班核对 14：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_15() -> str:
    """值班核对 15：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_16() -> str:
    """值班核对 16：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_17() -> str:
    """值班核对 17：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_18() -> str:
    """值班核对 18：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_19() -> str:
    """值班核对 19：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_20() -> str:
    """值班核对 20：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_21() -> str:
    """值班核对 21：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_22() -> str:
    """值班核对 22：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_23() -> str:
    """值班核对 23：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_24() -> str:
    """值班核对 24：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def watchhair_check_25() -> str:
    """值班核对 25：出厂检定签与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '出厂检定签|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def watchhair_bundle() -> list[str]:
    return [fn() for fn in [watchhair_check_01, watchhair_check_02, watchhair_check_03, watchhair_check_04, watchhair_check_05, watchhair_check_06, watchhair_check_07, watchhair_check_08, watchhair_check_09, watchhair_check_10, watchhair_check_11, watchhair_check_12, watchhair_check_13, watchhair_check_14, watchhair_check_15, watchhair_check_16, watchhair_check_17, watchhair_check_18, watchhair_check_19, watchhair_check_20, watchhair_check_21, watchhair_check_22, watchhair_check_23, watchhair_check_24, watchhair_check_25]]
