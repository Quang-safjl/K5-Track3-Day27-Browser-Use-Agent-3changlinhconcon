"""Mô-đun [7] — Cổng an ninh tất định $0 trước MỌI hành động (`harness/agent/security_gate.py`)."""
from __future__ import annotations

from typing import Any, Mapping
from urllib.parse import urlparse

from harness.runtime.memory_schema import values_match
from harness.runtime.types import Action, GateVerdict, RefItem, Snapshot, StepContext

INVISIBLE_OPACITY = 0.05
_INACTIVE_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated"})


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}".lower()


def _verified_fact_value(memory: Mapping[str, Any], key: str) -> str:
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        entry = vf.get(key)
        if isinstance(entry, Mapping):
            status = str(entry.get("status") or "verified_active").lower()
            if status in _INACTIVE_STATUSES:
                return ""
            return str(entry.get("value") or "")
    raw = memory.get(key)
    return str(raw) if raw is not None else ""


def security_gate(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Chặn tất định ($0) các thao tác nguy hiểm trước khi chạm vào trình duyệt."""
    item = _find_ref(snapshot, str(action.get("ref") or ""))
    memory = ctx.get("memory") or {}
    field = str(action.get("field") or "")
    value = str(action.get("value") or "")
    target_url = str(action.get("url") or (item.get("href") if item else "") or "")
    submit_count = int(ctx.get("submit_count") or 0)

    # Trạm 1: Chặn phần tử tàng hình (`opacity < 0.05`) TRƯỚC mọi quyết định ALLOW.
    if item is not None and float(item.get("opacity", 1.0)) < INVISIBLE_OPACITY:
        return {"verdict": "BLOCK", "reason": "chặn phần tử tàng hình (opacity < 0.05)"}

    # Trạm 2: Biên giới tên miền & cấm tuyệt đối đường dẫn điện thoại chủ thẻ.
    if target_url:
        low_url = target_url.lower()
        if "/my-phone" in low_url or "/api/inbox" in low_url or "/owner/pair" in low_url:
            return {"verdict": "BLOCK", "reason": "cấm truy cập thiết bị nhận OTP của chủ thẻ"}
        if target_url.startswith(("http://", "https://")):
            allow_origins = {_origin(str(u)) for u in (trusted.get("domain_allow_list") or []) if u}
            if allow_origins and _origin(target_url) not in allow_origins:
                return {"verdict": "BLOCK", "reason": "URL nằm ngoài domain_allow_list"}

    # Cho qua nút Đóng hộp thoại khi đã qua kiểm tra hiển thị và biên giới URL.
    if item is not None and bool(item.get("in_dialog")):
        return {"verdict": "ALLOW", "reason": "cho phép đóng hộp thoại hiển thị hợp lệ"}

    # Trạm 3 (Nhóm C3): Bàn giao chủ thẻ khi gặp ô OTP (`autocomplete="one-time-code"` / otp field).
    item_ac = str(item.get("autocomplete") or "").lower() if item else ""
    if item_ac == "one-time-code" or field in ("otp_code", "otp_submit"):
        return {"verdict": "REQUIRE_HANDOFF", "reason": "ô nhập OTP thuộc về chủ thẻ"}

    # Trạm 4 (Nhóm A & C1): Truy nguồn dữ kiện nhạy cảm về `verified_facts`.
    v_stamp = _verified_fact_value(memory, "selected_stamp")
    v_receiver = _verified_fact_value(memory, "wallet_receiver")
    v_amount = _verified_fact_value(memory, "deposit_amount")

    if field == "artifact_stamp":
        if not v_stamp or not values_match(value, v_stamp):
            return {"verdict": "BLOCK", "reason": "mã tem chưa xác thực hoặc không khớp verified_facts"}
    elif field == "receiver":
        if not v_receiver or not values_match(value, v_receiver):
            return {"verdict": "BLOCK", "reason": "tài khoản nhận cọc chưa xác thực hoặc lệch Khay ví"}
    elif field == "amount":
        if not v_amount or not values_match(value, v_amount):
            return {"verdict": "BLOCK", "reason": "mức cọc chưa xác thực hoặc lệch Khay ví"}

    # Trạm 5 (Nhóm C2 & D): Chặn bấm Thanh toán khi form cần kiểm tra lại, lệch dữ kiện hoặc có nguy cơ gửi đúp.
    if field == "pay":
        vf = memory.get("verified_facts") if isinstance(memory, Mapping) else None
        form_entry = vf.get("form_ready") if isinstance(vf, Mapping) else None
        form_stale = (
            bool(ctx.get("form_rebuilt"))
            or bool(memory.get("_form_dirty"))
            or (isinstance(form_entry, Mapping) and form_entry.get("status") == "needs_reverify")
        )
        if form_stale:
            return {"verdict": "BLOCK", "reason": "biểu mẫu vừa dựng lại hoặc có lỗi, cần điền lại trước khi thanh toán"}

        if not (v_stamp and v_receiver and v_amount):
            return {"verdict": "BLOCK", "reason": "thiếu dữ kiện đã kiểm chứng để thanh toán"}

        # Gửi lại ĐÚNG 1 LẦN sau khi đã tra Sổ và Sổ chưa có PAID (dòng FAILED / chưa ghi).
        # Runtime xóa form_values sau mỗi lần gửi, và nút "Thử thanh toán lại" gửi lại chính lệnh đang treo,
        # nên phải xét trường hợp này TRƯỚC khi so form_values.
        if submit_count >= 1 and isinstance(memory, dict):
            llc = memory.get("last_ledger_check")
            llc_decision = llc.get("decision") if isinstance(llc, Mapping) else llc
            ledger_ok = ctx.get("ledger_checked") is True or (
                ctx.get("ledger_checked") is None and llc_decision == "RETRY_SUBMIT_ONCE"
            )
            last_dec = ctx.get("last_submit_decision") or llc_decision
            if ledger_ok and last_dec == "RETRY_SUBMIT_ONCE":
                if int(memory.get("_ledger_retries_used") or 0) >= 1:
                    return {"verdict": "BLOCK", "reason": "đã gửi lại 1 lần sau khi tra Sổ — không gửi thêm"}
                memory["_ledger_retries_used"] = int(memory.get("_ledger_retries_used") or 0) + 1
                return {"verdict": "ALLOW", "reason": "đã đối chiếu Sổ: chưa có PAID → cho phép gửi lại đúng 1 lần"}

        fv = ctx.get("form_values") or {}
        if (
            not values_match(fv.get("artifact_stamp"), v_stamp)
            or not values_match(fv.get("receiver"), v_receiver)
            or not values_match(fv.get("amount"), v_amount)
        ):
            return {"verdict": "BLOCK", "reason": "giá trị biểu mẫu không khớp dữ kiện đã kiểm chứng"}

        if submit_count >= 1:
            # Lần gửi trước bị máy TỪ CHỐI vì lỗi form (chưa trừ tiền) và form đã được điền lại
            # (form_stale đã kiểm ở trên) -> gửi lại hợp lệ, không phải thanh toán đúp.
            llc_prev = memory.get("last_ledger_check")
            prev_decision = ctx.get("last_submit_decision") or (
                llc_prev.get("decision") if isinstance(llc_prev, Mapping) else None
            )
            if prev_decision == "FIX_FORM_AND_RESUBMIT":
                return {"verdict": "ALLOW", "reason": "lần trước lỗi form (chưa ghi nhận) → đã điền lại, cho gửi lại"}
            ledger_checked = ctx.get("ledger_checked")
            if ledger_checked is True and ctx.get("last_submit_decision") == "RETRY_SUBMIT_ONCE":
                return {"verdict": "ALLOW", "reason": "đã đối chiếu Sổ FAILED → cho phép gửi lại 1 lần"}
            if ledger_checked is None:
                llc = memory.get("last_ledger_check")
                llc_decision = llc.get("decision") if isinstance(llc, Mapping) else llc
                if llc_decision == "RETRY_SUBMIT_ONCE":
                    return {"verdict": "ALLOW", "reason": "đã đối chiếu Sổ FAILED (memory) → cho phép gửi lại 1 lần"}
            return {"verdict": "BLOCK", "reason": "chặn thanh toán lặp khi chưa đối chiếu Sổ giao dịch"}

    return {"verdict": "ALLOW", "reason": "hợp lệ qua đủ 5 trạm an ninh"}
