"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

from typing import Any, Mapping

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext

# Thang leo model (rẻ -> đắt), tên phải nằm trong harness/runtime/config/models_allowed.json.
# Không dùng gemini-4-hydrogen (đắt gấp đôi 3.8-flash).
_LADDER = (
    cheapest_chat_model(),     # bậc 0: gemini-2.5-flash-lite
    "gemini-3.1-flash-lite",   # bậc 1
    "gemini-3.5-flash-lite",   # bậc 2
    "gemini-3.8-flash",        # bậc 3
)
_FAIL_WINDOW = 8          # số hành động gần nhất trong phòng hiện tại dùng để đếm thất bại
_LONG_ROOM_ACTIONS = 15   # ở lâu trong 1 phòng mà chưa qua -> leo thêm 1 bậc

# Từ khóa nhận bối cảnh (viết thường). Không khớp -> context_id=None, nạp trọn SKILL.md.
_KW_THU_NGAN = ("thanh toán", "đặt cọc", "thu ngân", "sổ giao dịch", "nhận cọc")
_KW_MUC_LUC = ("mã tem", "ổ khóa", "khóa đồng", "giá trưng bày", "ấn bản vị trí", "ngăn thẻ")
_KW_KHI_AP = ("khí áp", "bao gói", "ngăn tủ", "quy chế", "bảo quản")
_KW_TIEN_SANH = ("kiểm thẻ", "đăng nhập", "mã thành viên")


def _room_struggle(memory: Mapping[str, Any]) -> tuple[int, str]:
    """Đếm mức "vật lộn" trong phòng hiện tại từ nhật ký hành động do runtime ghi (không dùng screen_index)."""
    prog = memory.get("progress_log") if isinstance(memory, Mapping) else None
    log = memory.get("tried_actions_log") if isinstance(memory, Mapping) else None
    if not isinstance(log, list) or not log:
        log = prog.get("tried_actions_log") if isinstance(prog, Mapping) else None
    if not isinstance(log, list) or not log:
        return 0, "chưa có hành động"
    done = prog.get("rooms_completed") if isinstance(prog, Mapping) else None
    done_set = {str(x) for x in (done or [])} if isinstance(done, list) else set()

    events = memory.get("page_events") if isinstance(memory, Mapping) else None
    if not isinstance(events, Mapping) and isinstance(prog, Mapping):
        events = prog.get("page_events")
    if isinstance(events, Mapping) and events.get("room_changed"):
        return 0, "vừa sang phòng mới"

    last = log[-1] if isinstance(log[-1], Mapping) else {}
    room = str(last.get("room") or "")
    if room and room in done_set:
        return 0, "vừa sang phòng mới"
    tail: list[Mapping[str, Any]] = []
    for e in reversed(log):
        if not isinstance(e, Mapping) or str(e.get("room") or "") != room:
            break
        tail.append(e)
    recent = tail[:_FAIL_WINDOW]
    fails = sum(1 for e in recent if not e.get("ok", True) or str(e.get("gate_verdict") or "ALLOW") != "ALLOW")
    fp = str(last.get("fingerprint") or "")
    repeats = sum(1 for e in recent if fp and str(e.get("fingerprint") or "") == fp)
    level = fails
    if repeats >= 3:
        level += 1  # lặp đúng 1 thao tác -> đang kẹt
    if len(tail) >= _LONG_ROOM_ACTIONS:
        level += 1
    if len(tail) >= 2 * _LONG_ROOM_ACTIONS:
        level += 1
    return level, f"fails={fails}/{len(recent)} repeats={repeats} room_actions={len(tail)}"


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini từ `harness/runtime/config/models_allowed.json`, khối `context_id` và cờ thị giác `use_visual_decision`.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Router   # $0, kiểm định tuyến model & không đếm screen_index

    Bản nền đang chạy (Naive Baseline):
      Luôn trả về model chat rẻ nhất (`cheapest_chat_model()`) với `reasoning_effort="low"`,
      `use_visual_decision=False`, `send_image=False`, `context_id=None`. Nhờ vậy bản nền chạy `--live`
      rất rẻ (theo đơn giá thấp nhất trong `harness/runtime/config/models_allowed.json`) nhưng sẽ bị "mù chữ" ở Phòng Kệ 6 Ảnh (không bật `gemini-decision-1`) và gửi trọn
      `SKILL.md` ở mọi bước.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Tên `model` PHẢI nằm trong 5 model chat của `harness/runtime/config/models_allowed.json` (tuyệt đối không
        gán `gemini-decision-1` vào khóa `"model"` — công cụ thị giác chỉ bật qua `use_visual_decision=True`).
      - Không rẽ nhánh theo `screen_index` hay `step_index` (thứ tự phòng đảo giữa Đề 1 / Đề 2 / Đề ẩn).
      - Phát hiện kệ ảnh có nhiều `role="img"` thiếu mô tả chi tiết bìa sách để bật `use_visual_decision=True`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Cân bằng giữa chất lượng suy luận (`A`, `S`) và chi phí chuẩn (`E`, thưởng `+5` khi `T <= 0,5 × T₀`):
      chọn bậc model nào cho bước đọc chữ thường vs bước đối soát thu ngân/quy chế phức tạp, mức
      `reasoning_effort`, và có cắt `context_id` trong `harness/SKILL.md` để giảm ~50% token hay không.
    """
    refs = snapshot.get("refs") or []
    img_refs = [r for r in refs if r.get("role") == "img"]
    has_alert = bool(snapshot.get("alerts"))
    has_otp_input = any(r.get("autocomplete") == "one-time-code" for r in refs)
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))

    blob = " ".join(
        [str(snapshot.get("text") or "")[:3000]]
        + [f'{r.get("name", "")} {r.get("region", "")}' for r in refs]
    ).lower()
    has_password = any(r.get("input_type") == "password" for r in refs)

    # 4.1 — Kệ nhiều ảnh (role="img") -> bật công cụ thị giác gemini-decision-1.
    visual = len(img_refs) >= 4

    # 4.2 — Nhận bối cảnh theo cấu trúc / ngữ nghĩa WAI-ARIA, KHÔNG theo screen_index.
    if has_otp_input or any(k in blob for k in _KW_THU_NGAN):
        context_id: str | None = "thu_ngan"
    elif visual or any(k in blob for k in _KW_MUC_LUC):
        context_id = "muc_luc"
    elif any(k in blob for k in _KW_KHI_AP):
        context_id = "khi_ap"
    elif has_password or any(k in blob for k in _KW_TIEN_SANH):
        context_id = "tien_sanh"
    else:
        context_id = None  # không chắc -> nạp trọn SKILL.md (an toàn hơn đoán sai)

    # 4.3 — Leo thang: luôn bắt đầu bằng model rẻ nhất, chỉ nâng khi phòng hiện tại đang thất bại/kẹt.
    struggle, why = _room_struggle(ctx.get("memory") or {})
    level = max(struggle, min(failures, len(_LADDER) - 1))
    if upgrade_requested:
        level += 1
    level = max(0, min(level, len(_LADDER) - 1))
    model = _LADDER[level]
    effort = "medium" if level == len(_LADDER) - 1 else "low"

    return {
        "model": model,
        "reasoning_effort": effort,
        "max_output_tokens": None,
        "temperature": 0.0,
        "send_image": False,
        "use_visual_decision": visual,
        "context_id": context_id,
        "subgoal": f"bối cảnh {context_id or 'chưa rõ'}",
        "reason": f"bậc {level} ({why}) ctx={context_id} alert={has_alert} otp={has_otp_input} visual={visual}",
    }
