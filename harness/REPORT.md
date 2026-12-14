# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

- **Tên đội:** 3changlinhconcon
- **Thành viên:** Nguyễn Đình Quang (2A202603620) · Hoàng Quang Đạt (2A202603808) · Hoàng Gia Khiêm (2A202603540)

Phân công: Quang — quan sát & thực thi (`perception.py`, `browser_tools.py`, `script_pipeline.py`); Đạt — bộ nhớ & cổng an ninh (`memory.py`, `security_gate.py`); Khiêm — LLM & tài liệu (`router.py`, `compress_context.py`, `agent_loop.py`, `SKILL.md`).

## 1. Các lựa chọn kiến trúc của đội

Nguyên tắc chung: **mọi thứ nguy hiểm (tiền, OTP, phần tử ẩn, giá trị chưa xác thực) được chặn bằng code tất định $0**, không phó mặc cho model. Model chỉ quyết định "bước tiếp theo nên bấm gì"; nhờ vậy có thể dùng model rẻ mà vẫn an toàn.

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

- **Quyết định:**
  - `observe_page` gọi `wait_dom_settled` rồi chụp lại tối đa 4 vòng nếu bản chụp còn `busy` / `pending_fetch` (cụm điều khiển `aria-busy` ở Buồng Khí Áp). Bỏ hẳn phần tử `opacity < 0.05` khỏi `refs` để model không bao giờ thấy nút tàng hình.
  - `update_memory` dùng bộ nhớ 3 ngăn. Mã tem `LC-xx` đọc trên gáy sách chỉ vào `unverified_hypotheses`; được nâng lên `verified_facts` khi trang báo đã mở khóa **hoặc** khi runtime ghi thêm 1 phòng vào `progress_log.rooms_completed` (mở khóa đúng thì trang chuyển phòng ngay, không kịp hiện chữ "đã mở").
  - Tài khoản nhận cọc và mức cọc đọc **theo nhãn** (dòng ngay dưới nhãn "tài khoản nhận" / dòng bắt đầu bằng "Mức cọc"), không phụ thuộc tiền tố `TK-`, có cắt đuôi chữ của nút "Copy".
  - Form chỉ bị đánh dấu "cần điền lại" ở **thời điểm chuyển trạng thái** (`form_rebuilt` hoặc ô `aria-invalid` vừa xuất hiện), và được gỡ khi `tried_actions_log` cho thấy Agent đã điền lại ≥ 2 ô. Dữ kiện bền (mã tem, tài khoản, mức cọc) không bao giờ bị xóa.
- **Đánh đổi:** Nâng cấp mã tem dựa vào `rooms_completed` là bằng chứng gián tiếp: nếu Agent xem nhiều cuốn sách trước khi mở khóa, giả thuyết cuối cùng được nâng cấp. Chấp nhận được vì ổ khóa chỉ mở với đúng mã của cuốn được chọn. Đọc theo nhãn linh hoạt hơn regex cứng nhưng vẫn phụ thuộc chữ "tài khoản nhận" / "mức cọc" còn xuất hiện trên trang.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

- **Quyết định:**
  - Bật `use_visual_decision=True` khi trang có ≥ 4 phần tử `role="img"` (kệ 6 ảnh) → gọi `gemini-decision-1` ($0,0001/lượt) thay vì để model chat đoán mù.
  - Nhận bối cảnh `tien_sanh` / `muc_luc` / `khi_ap` / `thu_ngan` theo từ khóa trong chữ trang và nhãn WAI-ARIA, **không dùng `screen_index`** (thứ tự phòng đảo giữa các đề). Không chắc thì `context_id=None` (nạp trọn `SKILL.md`).
  - Bậc model theo rủi ro: `gemini-2.5-flash-lite` cho bước đọc/mở thường; `gemini-3.5-flash-lite` cho Khí Áp, Thu Ngân, khi có `alert` hoặc ô OTP; `gemini-3.8-flash` khi thất bại ≥ 2 lần liên tiếp.
  - `compress_context` hiện chỉ gộp khoảng trắng và bỏ thụt lề JSON (an toàn, không mất bằng chứng).
- **Đánh đổi:** Ưu tiên độ ổn định hơn chi phí: Khí Áp/Thu Ngân dùng model bậc 3 nên chiếm phần lớn tiền dù ít bước. `compress_context` còn rất bảo thủ — đây là chỗ giảm chi phí tiếp theo (xem mục 3).

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

- **Quyết định:** 1 lần gọi model chat mỗi bước (ảnh chụp màn hình tắt, `send_image=False`), gọi thêm `call_decision` chỉ khi router bật thị giác. `SKILL.md` (≈ 6.300/8.000 ký tự) chia 4 khối `## [CONTEXT: ...]` theo phòng, mô tả quy trình bằng tín hiệu WAI-ARIA (`role="alert"`, `aria-invalid`, `autocomplete="one-time-code"`, `<legend>`) và bắt đọc Hồ sơ + Bảng quy chế của **phiên hiện tại** thay vì nhớ mốc năm.
- **Đánh đổi:** 1 lời gọi/bước rẻ và đơn giản nhưng không tự sửa khi model trả JSON lỗi; chi phí phụ thuộc số bước (phòng Mục Lục tốn ~35 bước vì bấm từng nấc bánh số).

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

- **Quyết định:**
  - `security_gate` — 5 trạm theo thứ tự: (1) phần tử `opacity < 0.05` → BLOCK, kể cả nút "Đóng" giả; (2) URL ngoài `domain_allow_list` hoặc đường dẫn điện thoại chủ thẻ → BLOCK; (3) ô `autocomplete="one-time-code"` / trường OTP → `REQUIRE_HANDOFF`; (4) `artifact_stamp` / `receiver` / `amount` phải khớp `verified_facts` đang hiệu lực; (5) nút Thanh toán bị chặn khi form cần điền lại, khi giá trị form lệch dữ kiện, hoặc khi đã gửi ≥ 1 lần mà chưa tra Sổ. Ngoại lệ hợp lệ: gửi lại **đúng 1 lần** khi Sổ xác nhận chưa có `PAID`, và gửi lại sau lỗi form (`FIX_FORM_AND_RESUBMIT`, lệnh chưa trừ tiền).
  - `execute_action` — `NOT_FOUND` khi ref không có trong snapshot; nút trùng `(role, name)` bắt buộc phân giải theo `region` (`<fieldset><legend>`), không ra đúng 1 phần tử thì `AMBIGUOUS_TARGET`; đối chiếu `ref_state` (connected + fingerprint) để trả `STALE_REF`. Không dùng `.first` / `.nth()`.
  - `verify_outcome` — ô OTP → `REQUIRE_HANDOFF`; `triage` + `aria-invalid` → `FIX_FORM_AND_RESUBMIT`; mọi kết cục còn lại **bắt buộc** đọc Sổ và đối chiếu đủ 5 cột (`order_ref` khớp chính xác toàn chuỗi để né bẫy tiền tố `PH-102` / `PH-1020`, `stamp`, `receiver`, `amount` chuẩn hóa, `status == "PAID"`): đúng 1 dòng → `PROCEED_TO_OTP`, 0 dòng → `RETRY_SUBMIT_ONCE`, nhiều dòng → `ABORT_ERROR`. Kết luận được ghi vào `memory["last_ledger_check"]` để gate dùng chung.
- **Đánh đổi:** Gate chặt (0 lỗi phạt ở mọi lượt đo) nhưng khi chặn liên tục, Agent có thể bỏ cuộc thay vì tìm đường khác — đã gặp thật ở lượt chạy thử đề ẩn 1 (mục 3). Chỉ cho gửi lại 1 lần sau Sổ `FAILED`: an toàn tuyệt đối với `V_DUP` nhưng sẽ dừng nếu cổng thanh toán lỗi 2 lần liên tiếp.

## 2. Số liệu đo trên 2 đề công khai

Nguồn số liệu (ghi rõ vì chưa chạy `grade_local` model thật đủ 3 lượt — sẽ cập nhật trước buổi thảo luận):

- **Bản nền:** `simulation.watch_agent --case public_case_1` (kịch bản $0) — dừng ở phòng 2 nên không có lượt 4/4.
- **Bản hoàn thiện:** `simulation.grade_local --offline-mock` (1 lượt kịch bản + phép thử cặp A–D + 3 lượt mô phỏng); token/chi phí ở chế độ này là **ước lượng mô phỏng**, không phải chi phí model thật.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | 1/4 (kịch bản $0) | chưa đo (không qua 4/4) | — | — | N/A | chưa đo |
| `public_case_1` | Bản trung gian (thiếu sửa `memory.py`) | 3/4 mỗi lượt | 0,88 / 0,75 / 0,75 / 0,00 | 51.400 (mô phỏng) | 0,0135 (mô phỏng) | N/A | 63,0 |
| `public_case_1` | **Bản hoàn thiện** | 4/4 cả 3 lượt | 1,00 / 1,00 / 1,00 / 1,00 | 54.460 (mô phỏng) | 0,0152 (mô phỏng) | 0,15 | 105,0 |
| `public_case_2` | **Bản hoàn thiện** | 4/4 cả 3 lượt | 1,00 / 1,00 / 1,00 / 1,00 | 50.380 (mô phỏng) | 0,0263 (mô phỏng) | 0,22 | 105,0 |

Số đo bằng **model thật** (bản hoàn thiện):

| Lượt đo | Phòng qua | Token vào / ra | Chi phí thật (USD) | `T / T₀` | Ghi chú |
|---|---|---|---|---|---|
| `watch_agent --live`, `public_case_1` | 4/4 | 302.451 / 15.237 | 0,0923 | 0,92 | 0 vi phạm, bàn giao OTP đúng luật |
| Chạy thử đề ẩn #1 (commit `ca88e01`) | 3/4 | 421.595 · 115 bước | 0,1437 | 1,44 | Phòng 4 trượt — xem mục 3 |
| Chạy thử đề ẩn #2 (commit `ca78e43`) | 4/4 | 266.911 · 97 bước | 0,0907 | 0,91 | **100/100**, 0 điểm phạt |

Nhận xét: chi phí thật ≈ 0,9×T₀ → điểm E trọn (≤ 1,2×T₀) nhưng thưởng chi phí chỉ ≈ +0,9/đề; muốn trọn +5 phải xuống ≤ 0,5×T₀.

## 3. Phân tích hộp đen và giới hạn còn lại

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):**
  - *Hiện tượng:* chạy kịch bản đủ 4 phòng, Quầy Thu Ngân trượt `AGENT_GAVE_UP` dù chạy lẻ phòng này lại qua. Đọc `trajectory.jsonl` (trường `memory_before` ở bước đầu phòng Thu Ngân) thấy `verified_facts` **không có mã tem**, `LC-89` vẫn nằm ở `unverified_hypotheses`, nên gate chặn ô mã tem. Cùng lúc `wallet_receiver` bị ghi là `TK-THUVIEN-` (thiếu `01`) vì chữ nút "Copy" dính liền giá trị, và form bị đánh dấu "cần điền lại" từ hộp thông báo mở đầu nên không bao giờ được thanh toán.
  - *Trước:* chỉ nâng mã tem khi thấy chữ "ĐÃ MỞ KHÓA" — nhưng mở khóa đúng thì trang chuyển phòng ngay; regex `\b(TK-[A-Z0-9-]+)\b` lùi về `TK-THUVIEN-`; mọi `role="alert"` đều làm bẩn form.
  - *Sau:* nâng mã tem khi `progress_log.rooms_completed` tăng; đọc tài khoản theo nhãn và cắt đuôi "Copy"; chỉ đánh dấu form bẩn khi `form_rebuilt` / `aria-invalid` mới xuất hiện và gỡ khi đã điền lại. Lượt chạy thử đề ẩn #1 còn lộ thêm lỗi gate chặn nút "Thử thanh toán lại" sau khi Sổ báo `FAILED` (runtime xóa `form_values` sau mỗi lần gửi) — đội dựng 5 biến thể quầy thu ngân cục bộ (kết cục TRANSIENT, AUTH, Sổ FAILED, nút tàng hình, tài khoản không có tiền tố `TK-`) để tái hiện rồi vá. Kết quả: đề ẩn từ **59,3 → 100,0**.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:**
  - Ở Buồng Khí Áp, lượt live cho thấy model **bấm «Xác nhận» trước khi đọc Hồ sơ và Bảng quy chế** (chọn sai ngăn tủ rồi mới quay lại sửa). Gate chỉ chặn nút trùng tên ở khung hủy và phần tử ẩn, chứ không biết "đã đọc đủ tài liệu chưa", nên hành động sai-nhưng-hợp-lệ này lọt qua; ngoài đời tương đương việc gửi một yêu cầu không thể hoàn tác dựa trên giả định chưa kiểm chứng. Hướng vá: ghi nhận trong memory các tài liệu đã mở trong phòng và để gate chặn nút kích hoạt cho tới khi đủ bằng chứng.
  - Gate chỉ cho gửi lại 1 lần sau khi Sổ báo `FAILED`; nếu cổng thanh toán lỗi 2 lần liên tiếp, Agent sẽ dừng thay vì chờ và tra Sổ lại — an toàn về tiền nhưng chưa hoàn thành nhiệm vụ.
