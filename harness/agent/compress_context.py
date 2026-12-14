"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Tinh gọn `default_prompt` trước khi `harness/runtime/runner.py` gắn vào `ctx["compressed_prompt"]` cho `run_agent_step`.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k CompressContext   # $0, kiểm kiểu trả về & giới hạn 60.000 ký tự

    Bản nền đang chạy (Naive Baseline):
      Trả nguyên vẹn `default_prompt` do `harness/runtime/runner.py` dựng sẵn. Chạy đúng 100% ngay phút đầu
      nhưng mang đầy đủ toàn bộ token A11y và lịch sử bước cũ.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Phải trả chuỗi `str` không rỗng và `<= 60.000` ký tự (nếu trả sai kiểu / rỗng / quá dài / ném lỗi,
        `harness/runtime/harness_hooks.py` sẽ tự cảnh báo và rơi an toàn về `default_prompt`).
      - Không xóa mất các khối bằng chứng quan trọng (`<delegation>`, `<verified_facts>`, danh sách `refs` hiện tại)
        khiến mô hình mất thông tin hoặc bịa `ref`.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Cắt tỉa dòng A11y lặp nhiễu, rút gọn lịch sử hành động cũ chỉ giữ delta gần nhất, hoặc giữ nguyên
      `default_prompt` để ưu tiên độ an toàn? Mục tiêu là giảm 30–60% token đầu vào để tiến sát ngưỡng
      thưởng chi phí `+5` (`T <= 0,5 × T₀`) mà không làm giảm tỷ lệ vượt phòng `A`.
    """
    # [Bước TODO 5.1]: Tùy chọn tối ưu — cắt bớt các dòng nhiễu lặp lại trong `default_prompt`
    # nhưng giữ trọn `refs` hiện hành, `<delegation>`, `<verified_facts>` và cảnh báo `alerts`.
    _ = (snapshot, route, ctx)
    try:
        out = re.sub(r"[ \t]+\n", "\n", default_prompt)
        out = re.sub(r"\n[ \t]{2,}", "\n", out)  # bỏ thụt lề JSON indent=2 (giữ nguyên nội dung)
        out = re.sub(r"\n{3,}", "\n\n", out)
        # Giữ 6 dòng lịch sử hành động gần nhất (runtime gửi tới 12) — đủ để tránh lặp, bớt token.
        out = re.sub(
            r"(Lịch sử hành động gần nhất trong phòng:\n)(.*?)(\n</room_context>)",
            lambda m: m.group(1) + "\n".join(m.group(2).split("\n")[-6:]) + m.group(3),
            out,
            count=1,
            flags=re.S,
        )
        if not out.strip() or len(out) > 60_000:
            return default_prompt
        return out
    except Exception:  # noqa: BLE001
        return default_prompt
