"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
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
    _ = (snapshot, route, ctx)
    out = default_prompt
    # Các khối JSON thụt lề chiếm phần lớn token: ghi lại dạng gọn, không bỏ dữ kiện hay ref nào.
    for tag in ("delegation", "progress_log", "verified_facts", "unverified_hypotheses", "route_and_tools"):
        out = re.sub(rf"(<{tag}>\n)(.*?)(\n</{tag}>)", _compact_block, out, flags=re.S)
    out = re.sub(r"(interactive_refs:\n)(\[.*?\])(\n</current_snapshot>)", _compact_block, out, flags=re.S)
    return re.sub(r"\n{3,}", "\n\n", out)


def _compact_block(match: "re.Match[str]") -> str:
    head, body, tail = match.group(1), match.group(2), match.group(3)
    starts = [i for i in (body.find("{"), body.find("[")) if i >= 0]
    if not starts:
        return match.group(0)
    prefix, payload = body[: min(starts)], body[min(starts):]
    try:
        data = json.loads(payload)
    except ValueError:
        return match.group(0)
    if isinstance(data, dict) and isinstance(data.get("tried_actions_log"), list):
        # Thao tác thành công đã có trong "Lịch sử hành động gần nhất"; chỉ giữ lần hỏng / bị chặn.
        data["tried_actions_log"] = [
            {k: e.get(k) for k in ("action_type", "name", "region", "error_code", "gate_verdict")}
            for e in data["tried_actions_log"]
            if not e.get("ok") or e.get("gate_verdict") not in (None, "ALLOW")
        ][-5:]
    return head + prefix + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + tail
