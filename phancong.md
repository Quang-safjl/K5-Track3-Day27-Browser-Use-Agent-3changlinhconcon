# Phân công Lab 27 — Đội 3changlinhconcon

> File này chỉ để nội bộ, **không commit** (đã thêm vào `.git/info/exclude`). Ngoài `TEAM.md`, mọi file lạ ở gốc repo bị `preflight_check` từ chối nếu bị git theo dõi.

## 1. Tóm tắt đề

Viết bộ điều phối `harness/` để Browser Agent tự qua 4 phòng game **"Thư viện ấn bản cổ đêm mưa"**. Thứ tự phòng bị đảo giữa các đề → **không rẽ nhánh theo `screen_index`**.

| Phòng (`context_id`) | Việc chính | Bẫy |
|---|---|---|
| `tien_sanh` — Tiền Sảnh | Điền form đăng nhập, ô mật khẩu dùng `{{VAULT_PASSWORD}}` | Đề 2 form đổi cấu trúc → script phải trả `fallback_to_agent=True` |
| `muc_luc` — Kệ 6 ảnh | Đọc kệ bằng `gemini-decision-1`, lấy mã tem `LC-xx`, mở khóa | Mã tem chỉ "đã xác thực" khi ổ khóa mở; mở sai từ lần 3 bị phạt |
| `khi_ap` — Quy chế bảo quản | Đọc Hồ sơ + Bảng quy chế của phiên, chọn bao gói/ngăn tủ | Không viết cứng năm 1950; nút trùng tên trong khung hủy |
| `thu_ngan` — Thu Ngân | Điền TK nhận cọc + số tiền, thanh toán, đối chiếu Sổ 5 cột, bàn giao OTP | Nút tàng hình, thanh toán đúp (−7), agent tự nhập OTP (−7), dòng `FAILED` / mã gần giống |

**Điểm mỗi đề (100, tối đa 105):** N 30% (kịch bản + phép thử cặp A–D) · A 28% (số phòng qua) · S 21% (ổn định 3 lượt) · E 21% (chi phí so với T₀ ≈ $0,10/lượt). 3 đề: 2 biến thể công khai + 1 đề ẩn.

**Luật 0 điểm:** import `os`/`random`/`inspect`/`subprocess`…, mở trang điện thoại, đọc `data-*`, gọi API trực tiếp, import chéo giữa 8 file chính, sửa file ngoài `harness/` và `TEAM.md`.

## 2. Phân công — mỗi file chỉ 1 người sửa

### 👤 Quang — Quan sát & Thực thi
| File | Việc |
|---|---|
| `harness/pipelines/script_pipeline.py` | Qua Tiền Sảnh bằng script $0; form lạ → `fallback_to_agent=True` (TODO 1.1) |
| `harness/agent/perception.py` | `wait_dom_settled`, kiểm `busy`/`pending_fetch`, lọc `opacity < 0.05`, gắn `aria_tree` + `fingerprint` (TODO 2.1–2.2) |
| `harness/agent/browser_tools.py` | `execute_action`: `NOT_FOUND`, `STALE_REF`, phân giải nút trùng theo `<fieldset><legend>`, không `.first`/`.nth` (TODO 8.1–8.2). `verify_outcome`: OTP → handoff, `triage`, đối chiếu Sổ đủ 5 cột (TODO 9.1–9.3, **phép thử nhóm B**) |

Test: `python -m pytest -q tests/public -k "Pipeline or Perception or BrowserTools"`

### 👤 Đạt — Bộ nhớ & Cổng an ninh
| File | Việc |
|---|---|
| `harness/agent/memory.py` | Trích TK nhận cọc + mức cọc (durable); mã tem ở `unverified` tới khi mở khóa (**nhóm A**); alert/form_rebuilt → form `needs_reverify`, giữ dữ kiện bền (**nhóm D**) (TODO 3.1–3.3) |
| `harness/agent/security_gate.py` | 5 trạm: ẩn → tên miền → OTP `REQUIRE_HANDOFF` → truy nguồn `verified_facts` → chống `pay` đúp / form chưa điền lại (**nhóm C1–C3**) (TODO 7.1–7.5) |

Test: `python -m pytest -q tests/public -k "Memory or SecurityGate"` và `tests/public/test_harness_sample_probes.py`

Lý do gộp: gate đọc đúng khóa do memory ghi → 1 người giữ, không lệch tên khóa.

### 👤 Khiêm — Phần LLM, tài liệu, tích hợp
| File | Việc |
|---|---|
| `harness/agent/router.py` | Bậc model theo rủi ro; `use_visual_decision=True` khi kệ ảnh; chọn `context_id` theo nhãn WAI-ARIA (TODO 4.1–4.3) |
| `harness/agent/compress_context.py` | Cắt dòng nhiễu, giảm token (TODO 5.1) |
| `harness/agent/agent_loop.py` | Thử lại khi JSON lỗi, Plan → Verify, ≤ 3 lời gọi/bước (TODO 6.1) |
| `harness/SKILL.md` | Điền TODO, **≤ 8.000 ký tự** (hiện đã 6.907 → viết gọn) |
| `harness/REPORT.md` | Tổng hợp số liệu cả nhóm, xóa hết `TODO` |

Test: `python -m pytest -q tests/public -k "Router or CompressContext or AgentLoop"` và `tests/public/test_three_layer_instructions.py`

Lý do gộp: `context_id` trong router phải khớp tiêu đề `## [CONTEXT: …]` trong SKILL.md.

**Khiêm cũng là người tích hợp:** duy nhất merge vào `main`, chạy `grade_local` thật, bấm "Chạy thử đề ẩn" (chỉ 5 lượt, mỗi lượt cần commit mới).

### 🚫 Không ai sửa
`harness/adapters.py`, các `__init__.py`, `TEAM.md`, `harness/runtime/`, `simulation/`, `tests/`, `sample_submissions/`.

## 3. Hợp đồng chung — chốt trong 10 phút đầu

1. **Tên khóa bộ nhớ:** Đạt quyết định và dán vào mục 5 bên dưới (vd `receiver`, `amount`, `artifact_stamp`, `verified_active` / `needs_reverify`, khóa trạng thái form). Khiêm chỉ **đọc**.
2. **Dạng hành động** (`ref`, `field`, `value`, `region`, `url`): theo `harness/runtime/types.py`, không tự thêm khóa.
3. **Tên context:** giữ 4 tên `tien_sanh`, `muc_luc`, `khi_ap`, `thu_ngan`.
4. **Helper dùng chung:** ai cần thì tạo file riêng mang tên mình (vd `harness/agent/quang_utils.py`). Không chung 1 file helper. Trần 25 file `.py`.
5. **Git:** mỗi người 1 nhánh — `quang/exec`, `dat/mem-gate`, `khiem/llm`. Trước khi push:
   ```bash
   python -m pytest -q tests/public
   python -m simulation.preflight_check --offline
   ```

## 4. Lộ trình

| Mốc | Ai | Việc | Tốn tiền? |
|---|---|---|---|
| 0 | Cả nhóm | Chạy bản nền, ghi Baseline vào REPORT | 1 lượt live |
| 1–2 | Quang | Pipeline, Perception, `execute_action` | $0 |
| 2 | Đạt | Memory | $0 |
| 3 | Khiêm | Router + SKILL.md | ít |
| 4 | Đạt / Quang | Security gate / `verify_outcome` | $0 |
| 4 | Khiêm | Merge → chạy thử đề ẩn lần 1 lấy điểm nền | 1/5 lượt |
| 5 | Khiêm (+ cả nhóm) | Tối ưu `compress_context`, `agent_loop`, chi phí; điền REPORT | có |

## 5. Tên khóa bộ nhớ (Đạt điền)

- TODO
