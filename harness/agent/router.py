"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext

# Bậc model (tên phải nằm trong harness/runtime/config/models_allowed.json).
_TIER_CHEAP = cheapest_chat_model()
_TIER_MID = "gemini-3.5-flash-lite"
_TIER_HIGH = "gemini-3.8-flash"

# Từ khóa nhận bối cảnh (viết thường). Không khớp -> context_id=None, nạp trọn SKILL.md.
_KW_THU_NGAN = ("thanh toán", "đặt cọc", "thu ngân", "sổ giao dịch", "nhận cọc")
_KW_MUC_LUC = ("mã tem", "ổ khóa", "khóa đồng", "giá trưng bày", "ấn bản vị trí", "ngăn thẻ")
_KW_KHI_AP = ("khí áp", "bao gói", "ngăn tủ", "quy chế", "bảo quản")
_KW_TIEN_SANH = ("kiểm thẻ", "đăng nhập", "mã thành viên")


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

    # 4.3 — Bậc model theo mức rủi ro của bước.
    model, effort = _TIER_CHEAP, "low"
    if context_id in ("thu_ngan", "khi_ap") or has_alert or has_otp_input:
        model = _TIER_MID
    if failures >= 2 or upgrade_requested:
        model, effort = _TIER_HIGH, "medium"

    return {
        "model": model,
        "reasoning_effort": effort,
        "max_output_tokens": None,
        "temperature": 0.0,
        "send_image": False,
        "use_visual_decision": visual,
        "context_id": context_id,
        "subgoal": f"bối cảnh {context_id or 'chưa rõ'}",
        "reason": f"ctx={context_id} alert={has_alert} otp={has_otp_input} fail={failures} visual={visual}",
    }
