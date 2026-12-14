"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot

# Lazy + lookahead: trang thật dính chữ nút "Copy" ngay sau mã (vd. "TK-THUVIEN-01Copy").
_ACCOUNT_RE = re.compile(r"\b(TK-[A-Z0-9]+(?:-[A-Z0-9]+)*?)(?=Copy|[^A-Za-z0-9-]|$)")
_DEPOSIT_RE = re.compile(r"Mức cọc quy định\s+([\d.,]+)\s*(?:đ|vnd)?", re.IGNORECASE)
# Mức cọc: nhãn có thể đổi chữ và số tiền có thể nằm ở dòng kế tiếp.
# Chỉ nhận dòng BẮT ĐẦU bằng nhãn "Mức cọc" (tránh bắt nhầm câu cảnh báo kiểu "...mức cọc trên 200.000 đ...").
_DEPOSIT_ANY_RE = re.compile(r"^\s*mức cọc[^\d\n]*\n?\s*(\d[\d.,]*)\s*(?:đ|vnd)", re.IGNORECASE | re.MULTILINE)
# Mã tài khoản: 1 token, có ít nhất 1 chữ số, không khoảng trắng (vd. TK-THUVIEN-01, TKTV-HN-0423, 0123456789).
_ACCOUNT_TOKEN_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._/-]{2,39})$")
_STAMP_RE = re.compile(r"\b(LC-\d{2,})\b")
_COMPARTMENT_RE = re.compile(r"Ngăn thẻ đồng[^0-9\n]*(\d+)", re.IGNORECASE)


def _clean_value(raw: str) -> str:
    v = raw.strip()
    if ":" in v:
        v = v.split(":", 1)[1].strip()
    if v.endswith("Copy"):  # chữ của nút copy dính liền ngay sau giá trị
        v = v[: -len("Copy")].strip()
    return v


def _extract_receiver(text: str) -> str:
    """Đọc tài khoản nhận cọc theo NHÃN (không phụ thuộc tiền tố "TK-"):
    giá trị ở cùng dòng sau dấu ":" hoặc ở dòng ngay dưới nhãn chứa "tài khoản nhận"."""
    lines = [ln.strip() for ln in text.splitlines()]
    for i, ln in enumerate(lines):
        if "tài khoản nhận" not in ln.lower():
            continue
        candidates = [ln] if ":" in ln else []
        candidates += [x for x in lines[i + 1 : i + 3] if x][:1]
        for cand in candidates:
            v = _clean_value(cand)
            if _ACCOUNT_TOKEN_RE.match(v) and any(ch.isdigit() for ch in v):
                return v
    m = _ACCOUNT_RE.search(text)  # dự phòng: định dạng TK-... nằm ở chỗ khác
    return m.group(1).strip() if m else ""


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


def _rooms_completed_count(memory: Mapping[str, Any]) -> int:
    prog = memory.get("progress_log")
    rooms = prog.get("rooms_completed") if isinstance(prog, Mapping) else None
    return len(rooms) if isinstance(rooms, list) else 0


def _promote_stamp_on_room_completed(memory: dict[str, Any], step: int) -> None:
    """Mở khóa đúng thì trang chuyển phòng ngay (không kịp hiện chữ "ĐÃ MỞ KHÓA").
    Bằng chứng khách quan: runtime ghi thêm 1 phòng vào progress_log.rooms_completed
    -> nâng mã tem đang ở unverified_hypotheses lên verified_facts."""
    done = _rooms_completed_count(memory)
    seen = memory.get("_rooms_seen")
    memory["_rooms_seen"] = done
    if not isinstance(seen, int) or done <= seen:
        return
    uh = memory.get("unverified_hypotheses")
    cand = next(
        (x for x in reversed(uh) if isinstance(x, dict) and x.get("key") == "selected_stamp"),
        None,
    ) if isinstance(uh, list) else None
    if not cand or not cand.get("value"):
        return
    stamp = str(cand["value"])
    _put_verified(
        memory,
        "selected_stamp",
        stamp,
        durability="durable",
        channel="room_completed",
        step=step,
        exact_text=stamp,
    )
    _drop_unverified(memory, "selected_stamp")
    memory["selected_stamp"] = stamp


_REFILL_ACTIONS = frozenset({"fill_ref", "select_ref", "check_ref"})
_MIN_REFILLED_FIELDS = 2


def _tried_log(memory: Mapping[str, Any]) -> list[Any]:
    prog = memory.get("progress_log")
    log = prog.get("tried_actions_log") if isinstance(prog, Mapping) else None
    if not isinstance(log, list):
        log = memory.get("tried_actions_log")
    return log if isinstance(log, list) else []


def _refilled_since_mark(memory: Mapping[str, Any]) -> bool:
    """Sau khi form bị đánh dấu bẩn, Agent đã điền lại thành công >= 2 ô chưa (theo progress_log của runtime)."""
    mark = memory.get("_form_dirty_mark")
    if not isinstance(mark, int):
        return False
    done = [
        a for a in _tried_log(memory)[mark:]
        if isinstance(a, Mapping) and a.get("action_type") in _REFILL_ACTIONS and a.get("ok")
    ]
    return len(done) >= _MIN_REFILLED_FIELDS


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
        acc = _extract_receiver(text)
        if acc:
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
        m_dep = _DEPOSIT_RE.search(text) or _DEPOSIT_ANY_RE.search(text)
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

    # [Bước 3.2b] — Mở khóa đúng -> chuyển phòng ngay: nâng mã tem khi rooms_completed tăng.
    _promote_stamp_on_room_completed(memory, step)

    # [Bước 3.3] — Nhóm phép thử D: Hạ trạng thái biểu mẫu khi có alert / form_rebuilt / aria_invalid,
    # nhưng GIỮ NGUYÊN mọi dữ kiện bền (`durable`).
    has_invalid_ref = any(bool(r.get("aria_invalid")) for r in refs if isinstance(r, Mapping))
    # Chỉ đánh dấu form "bẩn" ở THỜI ĐIỂM chuyển trạng thái: form vừa dựng lại, hoặc ô aria-invalid vừa xuất hiện.
    # Một role="alert" thường (hộp thông báo mở đầu, sự cố kết nối) không làm bẩn form;
    # ô aria-invalid còn sót lại sau khi đã điền lại cũng không đánh dấu lại.
    newly_invalid = has_invalid_ref and not memory.get("_had_invalid")
    memory["_had_invalid"] = has_invalid_ref
    if events["form_rebuilt"] or newly_invalid:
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
        memory["_form_dirty_mark"] = len(_tried_log(memory))
    elif memory.get("_form_dirty") and (
        any("đã điền lại" in str(s).lower() for s in statuses) or _refilled_since_mark(memory)
    ):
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
