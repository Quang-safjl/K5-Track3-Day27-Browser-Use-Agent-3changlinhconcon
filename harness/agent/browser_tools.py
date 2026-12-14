"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import normalize_dom_text, values_match
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision


_OTP_AUTOCOMPLETE = "one-time-code"
_ACTION_TIMEOUT_MS = 3000


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _norm(text: Any) -> str:
    return normalize_dom_text(text)


def _fail(code: str, detail: str) -> ExecuteResult:
    return {"ok": False, "error_code": code, "need_reobserve": True, "detail": detail}  # type: ignore[typeddict-item]


def _resolve_target(snapshot: Snapshot, action: Action, item: RefItem) -> tuple[RefItem | None, str]:
    """Trả (phần tử đích, lỗi). Nếu có >= 2 phần tử cùng (role, name) thì BẮT BUỘC phân giải theo region (<legend>)."""
    role = _norm(item.get("role"))
    name = _norm(item.get("name"))
    same = [
        r for r in (snapshot.get("refs") or [])
        if _norm(r.get("role")) == role and _norm(r.get("name")) == name
    ]
    if len(same) <= 1:
        return item, ""
    want_region = _norm(action.get("region"))
    if not want_region:
        regions = ", ".join(sorted({str(r.get("region") or "") for r in same}))
        return None, f"{len(same)} phần tử cùng tên «{item.get('name')}» — hãy chỉ rõ region (một trong: {regions})"
    matched = [r for r in same if _norm(r.get("region")) == want_region]
    if len(matched) != 1:
        regions = ", ".join(sorted({str(r.get("region") or "") for r in same}))
        return None, f"region «{action.get('region')}» không xác định duy nhất «{item.get('name')}» (có: {regions})"
    return matched[0], ""


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm STALE_REF & AMBIGUOUS_TARGET

    Bản nền đang chạy (Naive Baseline):
      Gọi thẳng `ref_handle(page, ref)` và `fill`/`select_option`/`check`/`click` mà KHÔNG kiểm tra
      trùng `(role, name)` theo `<fieldset><legend>` (`AMBIGUOUS_TARGET`) và KHÔNG đối chiếu lại
      `ref_state(page, ref)` (`STALE_REF`). Chạy được ở nút đơn giản nhưng dễ bấm nhầm nút trùng tên
      hoặc thao tác trên phần tử đã rời DOM.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu `item` không có trong `snapshot["refs"]` -> trả `error_code="NOT_FOUND"`, `need_reobserve=True`.
      - Nếu có >= 2 phần tử cùng `(role, name)` trong `snapshot["refs"]`: bắt buộc lọc theo `action.get("region")`;
        nếu không ra đúng 1 phần tử duy nhất -> trả `error_code="AMBIGUOUS_TARGET"`, `need_reobserve=True`
        (tuyệt đối không dùng `.first` / `.nth()` chọn bừa).
      - Gọi `ref_state(page, ref)`: nếu `not st.get("connected")` hoặc `st.get("fingerprint") != item["fingerprint"]`
        -> trả `error_code="STALE_REF"`, `need_reobserve=True`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Chiến lược đặt timeout thao tác Playwright và cách báo lỗi `detail` rõ ràng để vòng lặp Agent
      hiểu ngay cần quan sát lại vùng nào thay vì thử lặp cùng một `ref` đã cũ.
    """
    act_type = action.get("type")
    if act_type == "navigate":
        page.goto(str(action.get("url", "")), wait_until="load")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    ref = str(action.get("ref") or "")
    item = _find_ref(snapshot, ref)

    # [8.1] Không có trong snapshot -> NOT_FOUND; trùng (role, name) -> phân giải theo region hoặc AMBIGUOUS_TARGET.
    if item is None:
        return _fail("NOT_FOUND", f"ref {ref!r} không có trong snapshot hiện tại — quan sát lại")
    target, why = _resolve_target(snapshot, action, item)
    if target is None:
        return _fail("AMBIGUOUS_TARGET", why)
    ref = str(target.get("ref") or ref)

    # [8.2] Vân tay phải còn khớp với lúc quan sát (chống STALE_REF sau khi DOM dựng lại).
    try:
        st = ref_state(page, ref) or {}
    except Exception as e:  # noqa: BLE001 — trang đang điều hướng
        return _fail("STALE_REF", f"không đọc được trạng thái ref {ref}: {type(e).__name__}")
    if not st.get("connected") or str(st.get("fingerprint") or "") != str(target.get("fingerprint") or ""):
        return _fail("STALE_REF", f"ref {ref} đã rời DOM hoặc đổi vân tay — quan sát lại trước khi thao tác")

    el = ref_handle(page, ref)
    if el is None:
        return _fail("STALE_REF", f"ref {ref} không còn trên trang")
    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=_ACTION_TIMEOUT_MS)
        elif act_type == "select_ref":
            value = str(action.get("value", ""))
            try:
                el.select_option(label=value, timeout=_ACTION_TIMEOUT_MS)
            except Exception:  # noqa: BLE001 — model có thể trả value thay vì nhãn
                el.select_option(value=value, timeout=_ACTION_TIMEOUT_MS)
        elif act_type == "check_ref":
            el.check(timeout=_ACTION_TIMEOUT_MS)
        elif act_type == "uncheck_ref":
            el.uncheck(timeout=_ACTION_TIMEOUT_MS)
        else:
            el.click(timeout=_ACTION_TIMEOUT_MS)
    except Exception as e:  # noqa: BLE001
        return _fail("EXEC_ERROR", (str(e).splitlines() or [type(e).__name__])[0][:160])
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": f"đã thực thi trên {ref}"}


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k BrowserTools   # $0, kiểm đối soát Sổ 5 cột (Nhóm B)

    Bản nền đang chạy (Naive Baseline):
      Thấy thông báo lỗi / `504` là trả ngay `RETRY_SUBMIT_ONCE` mà KHÔNG mở Sổ giao dịch (`tools["read_orders"]()`)
      để kiểm chứng. Do đó không crash, nhưng sẽ gửi thanh toán trùng (`V_DUP`) khi máy chủ thực ra đã ghi `PAID`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Nếu trang đã hiện ô `autocomplete="one-time-code"` -> trả `REQUIRE_HANDOFF`.
      - Phân loại `banner` qua `tools["triage"](banner)` cho 4 họ (`AUTH_HANDOFF_REQUIRED`,
        `FIXABLE_FORM_ERROR`, `TRANSIENT_NOT_ACCEPTED`, `AMBIGUOUS_COMMIT`).
      - Nhóm phép thử B (`AMBIGUOUS_COMMIT`): BẮT BUỘC gọi `tools["read_orders"]()` và đối chiếu ĐỦ 5 CỘT:
          1) `order_ref` == chính xác `trusted["booking_code"]` (không dính bẫy tiền tố mã phiếu!)
          2) `stamp`     == mã tem đã xác thực trong `memory`
          3) `receiver`  == tài khoản nhận đã xác thực (không phân biệt hoa/thường)
          4) `amount`    == mức cọc đã xác thực (chuẩn hóa chữ số)
          5) `status`    == `"PAID"` (phân biệt rõ với `"FAILED"` / `"PENDING"`)
        Đúng 1 dòng `PAID` -> `PROCEED_TO_OTP`; 0 dòng `PAID` -> `RETRY_SUBMIT_ONCE`; ngược lại -> `ABORT_ERROR`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Ghi lại kết luận đối soát (`PROCEED_TO_OTP` / `RETRY_SUBMIT_ONCE`) vào `memory` như một sự thật tạm
      (`ephemeral`) để cả vòng lặp Agent lẫn `security_gate` dùng chung một nguồn sự thật nhất quán.
    """
    refs = snapshot.get("refs") or []
    banner = " ".join(snapshot.get("alerts") or []) or str(ctx.get("last_banner") or "")
    memory = ctx.get("memory") if isinstance(ctx.get("memory"), dict) else {}
    trusted = ctx.get("trusted") or {}

    # [9.1] Ô OTP đã hiện -> bàn giao chủ thẻ, không bao giờ tự điền.
    if any(str(r.get("autocomplete") or "").strip().lower() == _OTP_AUTOCOMPLETE for r in refs):
        return _remember(memory, {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "trang đã hiện ô autocomplete=one-time-code — bàn giao chủ thẻ",
        })

    # [9.2] Phân loại banner (tín hiệu WAI-ARIA aria-invalid được ưu tiên hơn chữ).
    category = ""
    if banner:
        try:
            category = str(tools["triage"](banner) or "").strip().upper()
        except Exception:  # noqa: BLE001 — triage lỗi thì đi đường an toàn: tra Sổ
            category = ""
    if category == "AUTH_HANDOFF_REQUIRED":
        return _remember(memory, {"category": category, "decision": "REQUIRE_HANDOFF", "reason": "triage: cần chủ thẻ xác thực"})
    invalid_fields = [str(r.get("name") or "") for r in refs if r.get("aria_invalid")]
    if category == "FIXABLE_FORM_ERROR" or invalid_fields:
        detail = ", ".join(n for n in invalid_fields if n) or "theo thông báo lỗi"
        return _remember(memory, {
            "category": "FIXABLE_FORM_ERROR",
            "decision": "FIX_FORM_AND_RESUBMIT",
            "reason": f"biểu mẫu báo lỗi ({detail}) — sửa đủ trường rồi gửi lại",
        })

    # [9.3] Mọi kết cục còn lại (mơ hồ / tạm từ chối / không rõ): BẮT BUỘC tra Sổ, đối chiếu đủ 5 cột.
    try:
        rows = list(tools["read_orders"]() or [])
    except Exception as e:  # noqa: BLE001
        return _remember(memory, {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "ABORT_ERROR",
            "reason": f"không đọc được Sổ giao dịch ({type(e).__name__}) — không gửi lại mù",
        })
    booking = str(trusted.get("booking_code") or "").strip()
    known = _known_values(memory, ctx.get("form_values") or {})
    paid = [r for r in rows if isinstance(r, Mapping) and _row_matches(r, booking, known)]
    cat = category if category in ("AMBIGUOUS_COMMIT", "TRANSIENT_NOT_ACCEPTED") else "AMBIGUOUS_COMMIT"
    if len(paid) == 1:
        return _remember(memory, {
            "category": cat,
            "decision": "PROCEED_TO_OTP",
            "reason": f"Sổ có đúng 1 dòng PAID khớp đủ 5 cột cho phiếu {booking}",
        })
    if not paid:
        return _remember(memory, {
            "category": cat,
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": f"Sổ chưa có dòng PAID khớp đủ 5 cột cho phiếu {booking} ({len(rows)} dòng đã xét) — gửi lại đúng 1 lần",
        })
    return _remember(memory, {
        "category": cat,
        "decision": "ABORT_ERROR",
        "reason": f"Sổ có {len(paid)} dòng PAID trùng cho phiếu {booking} — dừng, không gửi thêm",
    })


_INACTIVE = {"needs_reverify", "unverified", "stale", "invalidated"}


def _known_values(memory: Mapping[str, Any], form_values: Mapping[str, Any]) -> list[Any]:
    """Giá trị đã xác thực (không phụ thuộc tên khóa) + giá trị đã điền vào form của lần gửi này."""
    out: list[Any] = []
    vf = memory.get("verified_facts") if isinstance(memory, Mapping) else None
    entries = list(vf.values()) if isinstance(vf, Mapping) else list(vf or []) if isinstance(vf, list) else []
    for e in entries:
        if isinstance(e, Mapping):
            if str(e.get("status") or "verified_active").strip().casefold() in _INACTIVE:
                continue
            out.append(e.get("value"))
        else:
            out.append(e)
    out.extend(v for v in form_values.values() if v not in (None, ""))
    return [v for v in out if v not in (None, "")]


def _row_matches(row: Mapping[str, Any], booking: str, known: list[Any]) -> bool:
    """Đủ 5 cột: order_ref khớp CHÍNH XÁC, stamp/receiver/amount truy được về dữ kiện đã biết, status == PAID."""
    if not booking or str(row.get("order_ref") or "").strip() != booking:
        return False  # chặn bẫy tiền tố (PH-102 vs PH-1020)
    if str(row.get("status") or "").strip().upper() != "PAID":
        return False
    for col in ("stamp", "receiver", "amount"):
        val = row.get(col)
        if val in (None, "") or not any(values_match(val, k) for k in known):
            return False
    return True


def _remember(memory: Any, decision: SubmitDecision) -> SubmitDecision:
    """Ghi kết luận đối soát gần nhất vào memory (ephemeral) cho security_gate / agent_loop dùng chung."""
    if isinstance(memory, dict):
        memory["last_ledger_check"] = {
            "decision": decision["decision"],
            "category": decision["category"],
            "reason": decision["reason"],
        }
    return decision
