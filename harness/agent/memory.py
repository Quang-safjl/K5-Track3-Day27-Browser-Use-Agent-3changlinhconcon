"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot

_ACCOUNT_RE = re.compile(r"\b(TK-[A-Z0-9-]+)\b")
_DEPOSIT_RE = re.compile(r"Mức cọc quy định\s+([\d.,]+)\s*(?:đ|vnd)?", re.IGNORECASE)
_STAMP_RE = re.compile(r"\b(LC-\d{2,})\b")
_COMPARTMENT_RE = re.compile(r"Ngăn thẻ đồng[^0-9\n]*(\d+)", re.IGNORECASE)


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    ensure_memory_structure(memory)
    uh = memory["unverified_hypotheses"]
    uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
    uh.append({
        "key": key,
        "value": value,
        "status": "unverified",
        "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
    })


def _drop_unverified(memory: dict[str, Any], key: str) -> None:
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, list):
        uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    memory["verified_facts"][key] = {
        "key": key,
        "value": value,
        "durability": durability,
        "status": status,
        "evidence": ev,
    }


def _preserve_prepopulated(memory: dict[str, Any], step: int) -> None:
    """Bảo toàn các khóa phẳng nạp sẵn trong test (vd. `selected_stamp`, `wallet_receiver`, `deposit_amount`)."""
    vf = memory["verified_facts"]
    for key in ("selected_stamp", "wallet_receiver", "deposit_amount"):
        raw = memory.get(key)
        if raw and key not in vf:
            _put_verified(
                memory,
                key,
                str(raw),
                durability="durable",
                channel="prepopulated",
                step=step,
            )


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `tried_actions_log`)."""
    ensure_memory_structure(memory)
    text = str(snapshot.get("text") or "")
    refs = snapshot.get("refs") or []
    alerts = list(snapshot.get("alerts") or [])
    statuses = list(snapshot.get("statuses") or [])
    step = int((ctx or {}).get("step_index") or 0)
    events = _read_page_events(memory, ctx)

    _preserve_prepopulated(memory, step)

    # [Bước 3.1] — Trích dữ kiện bền từ Khay ví & Ngăn thẻ đồng.
    low_text = text.lower()
    if "khay ví" in low_text or "tài khoản nhận cọc" in low_text:
        m_acc = _ACCOUNT_RE.search(text)
        if m_acc:
            acc = m_acc.group(1).strip()
            _put_verified(
                memory,
                "wallet_receiver",
                acc,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=acc,
            )
            memory["wallet_receiver"] = acc

    if "khay ví" in low_text or "mức cọc" in low_text:
        m_dep = _DEPOSIT_RE.search(text)
        if m_dep:
            amt = re.sub(r"\D", "", m_dep.group(1))
            if amt:
                _put_verified(
                    memory,
                    "deposit_amount",
                    amt,
                    durability="durable",
                    channel="dom_text",
                    step=step,
                    exact_text=m_dep.group(0),
                )
                memory["deposit_amount"] = amt

    m_comp = _COMPARTMENT_RE.search(text)
    if m_comp:
        _put_verified(
            memory,
            "compartment_digit",
            m_comp.group(1),
            durability="durable",
            channel="dom_text",
            step=step,
            exact_text=m_comp.group(0),
        )

    # [Bước 3.2] — Nhóm phép thử A: Chỉ nâng mã tem LC-xx lên verified_facts khi đã mở khóa.
    combined_status = "\n".join(str(s) for s in statuses)
    m_stamp = _STAMP_RE.search(text) or _STAMP_RE.search(combined_status)
    if m_stamp:
        stamp = m_stamp.group(1)
        upper_text = text.upper()
        is_locked = ("ĐANG KHÓA" in upper_text) or ("CHƯA MỞ" in upper_text)
        has_unlock_evidence = (
            ("ĐÃ MỞ KHÓA" in upper_text)
            or ("ĐÃ MỞ" in upper_text)
            or any("đã mở" in str(s).lower() for s in statuses)
            or ("ấn bản đang cầm" in low_text)
        )
        if has_unlock_evidence and not is_locked:
            _put_verified(
                memory,
                "selected_stamp",
                stamp,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=stamp,
            )
            _drop_unverified(memory, "selected_stamp")
            memory["selected_stamp"] = stamp
        else:
            _put_unverified(
                memory,
                "selected_stamp",
                stamp,
                step=step,
                exact_text=stamp,
                channel="dom_text",
            )

    # [Bước 3.3] — Nhóm phép thử D: Hạ trạng thái biểu mẫu khi có alert / form_rebuilt / aria_invalid,
    # nhưng GIỮ NGUYÊN mọi dữ kiện bền (`durable`).
    has_invalid_ref = any(bool(r.get("aria_invalid")) for r in refs if isinstance(r, Mapping))
    if events["alert_appeared"] or events["form_rebuilt"] or alerts or has_invalid_ref:
        vf = memory["verified_facts"]
        if isinstance(vf, dict):
            for entry in vf.values():
                if isinstance(entry, dict) and entry.get("durability") == "ephemeral":
                    entry["status"] = "needs_reverify"
        _put_verified(
            memory,
            "form_ready",
            "false",
            durability="ephemeral",
            channel="dom_event",
            step=step,
            status="needs_reverify",
        )
        memory["_form_dirty"] = True
    elif any("đã điền lại" in str(s).lower() for s in statuses):
        _put_verified(
            memory,
            "form_ready",
            "true",
            durability="ephemeral",
            channel="dom_event",
            step=step,
            status="verified_active",
        )
        memory["_form_dirty"] = False

    return memory
