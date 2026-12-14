"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

import re

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext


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
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))

    names = " | ".join(f"{r.get('name', '')} {r.get('region', '')}" for r in refs)
    shelf = sum(1 for r in refs if r.get("role") == "img") >= 3
    has_otp = any(r.get("autocomplete") == "one-time-code" for r in refs)

    # Nhận diện khu vực theo đồ vật / biểu mẫu trên trang, không theo số màn.
    if has_otp or re.search(r"Khay ví|Máy thu ngân|Sổ giao dịch|đặt cọc|Sự cố", names, re.I):
        context_id, model = "thu_ngan", "gemini-3.5-flash-lite"
    elif re.search(r"Hồ sơ|quy chế|Trạm điều khiển|tủ kính|bao gói|Ngăn Tủ", names, re.I):
        context_id, model = "khi_ap", "gemini-3.5-flash-lite"
    elif shelf or re.search(r"Tờ dặn|Ngăn thẻ|Hộp kho|Đèn |Bánh số|ấn bản", names, re.I):
        context_id, model = "muc_luc", "gemini-3.1-flash-lite"
    elif re.search(r"Trạm kiểm thẻ|Mật khẩu", names, re.I) or any(r.get("input_type") == "password" for r in refs):
        context_id, model = "tien_sanh", cheapest_chat_model()
    else:
        context_id, model = None, "gemini-3.1-flash-lite"

    # Phòng đơn giản tắt suy luận cho rẻ; lỗi lặp lại sẽ tự nâng bậc ở dưới.
    effort = "none" if context_id in ("tien_sanh", "muc_luc") else "low"
    reason = f"khu vực {context_id or 'chưa rõ'}"
    if failures >= 2 or upgrade_requested:
        model, effort = "gemini-3.8-flash", "medium"
        reason = "lỗi lặp lại, nâng bậc model"

    return {
        "model": model,
        "reasoning_effort": effort,
        "max_output_tokens": None,
        "temperature": 0.0,
        "send_image": False,
        "use_visual_decision": shelf,
        "context_id": context_id,
        "subgoal": context_id or "",
        "reason": reason,
    }
