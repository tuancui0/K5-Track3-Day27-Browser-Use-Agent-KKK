"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.agent.rule_planner import plan
from harness.runtime.types import Snapshot, StepContext

VALID_TYPES = frozenset({
    "click_ref", "fill_ref", "select_ref", "check_ref", "navigate", "visual_triage_shelf",
    "set_lock_wheels", "request_handoff", "wait", "done",
})


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi vòng suy luận 1 bước bằng công cụ đo lường `llm_tools` (chỉ chạy ở chế độ `--live`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k AgentLoop   # $0, kiểm gọi llm_tools giả lập & trần 3 calls/bước

    Bản nền đang chạy (Naive Baseline):
      Gọi thật 1 lượt model chat ngay từ phút đầu (`compose_system_prompt` -> `call_chat` với
      `ctx["compressed_prompt"]` -> trả `resp.get("parsed")`) để toàn bộ lời gọi LLM nằm minh bạch
      trong tay đội (không giấu sau hậu trường). Mọi hành động trả về VẪN bắt buộc đi qua
      `security_gate` và `execute_action`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Mọi lời gọi AI đi qua `llm_tools["call_chat"]` hoặc `llm_tools["call_decision"]` (được ghi sổ
        `ledger.jsonl`, bị chặn cứng tối đa `3` lần gọi/bước và trần `$0,35`/lượt chạy).
      - Trả về `dict` hành động có `"type"` hợp lệ (`click_ref`, `fill_ref`, `select_ref`, `check_ref`,
        `navigate`, `visual_triage_shelf`, `set_lock_wheels`, `request_handoff`, `wait`, `done`)
        hoặc `None` (nếu muốn fallback về luồng 1-call dự phòng của runtime).

    [Lựa chọn kiến trúc · Architecture Choice]:
      Giữ nguyên 1-call gọn nhẹ tiết kiệm chi phí, thêm nhánh retry sửa JSON khi model trả lỗi cú pháp,
      kết hợp `call_decision` để phân loại nhanh, hay dựng vòng 2-call *Planner (`2.5-flash-lite`) ->
      Verifier (`3.5-flash-lite`)* cho riêng bước nhạy cảm (vẫn trong trần 3 calls/bước)?
    """
    # Tới ô mã xác thực thì bàn giao ngay, không tốn lượt gọi model.
    otp = next((r for r in snapshot.get("refs") or [] if r.get("autocomplete") == "one-time-code"), None)
    if otp is not None:
        return {"type": "request_handoff", "ref": otp.get("ref"), "reason": "bàn giao mã xác thực cho chủ thẻ"}

    # Bước nhận ra chắc chắn thì giải bằng code, không tốn lượt gọi model.
    planned = plan(snapshot, ctx)
    if planned is not None:
        if planned.get("type") == "set_lock_wheels":
            return _reach_lock(snapshot) or planned
        return planned

    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))

    # Lượt 2 chỉ chạy khi lượt 1 trả JSON hỏng / thiếu "type" (vẫn trong trần 3 lượt mỗi bước).
    for attempt in range(2):
        resp = llm_tools["call_chat"](
            system_prompt=sys_p,
            user_text=user_text if attempt == 0 else user_text + "\n\nChỉ trả đúng một JSON object có khoá \"type\".",
            model=str(route.get("model") or ""),
            reasoning_effort=str(route.get("reasoning_effort") or "default"),
            max_output_tokens=route.get("max_output_tokens"),
            temperature=route.get("temperature"),
            send_image=send_img,
        )
        parsed = resp.get("parsed") if isinstance(resp, Mapping) else None
        if isinstance(parsed, Mapping) and str(parsed.get("type") or "") in VALID_TYPES:
            if parsed.get("type") == "set_lock_wheels":
                return _reach_lock(snapshot) or dict(parsed)
            return dict(parsed)
    return None


def _reach_lock(snapshot: Snapshot) -> dict[str, Any] | None:
    """Model muốn xoay khoá khi chưa thấy bánh số (runtime sẽ chỉ `wait` và model lặp lại):
    đóng cận cảnh đang che, hoặc mở hộp khoá. None nếu bánh số đã hiện hoặc không tìm ra nút."""
    buttons = [r for r in snapshot.get("refs") or [] if r.get("role") == "button"]
    if any(str(r.get("name", "")).startswith("Bánh số") for r in buttons):
        return None
    target = next((r for r in buttons if str(r.get("name", "")).startswith("Cất lại")), None) or next(
        (r for r in buttons if r.get("region") == "Căn phòng" and re.search(r"Hộp kho|khóa đồng|khoá đồng", str(r.get("name", "")), re.I)),
        None,
    )
    if target is None:
        return None
    return {
        "type": "click_ref", "ref": target.get("ref"), "name": target.get("name"), "role": "button",
        "region": target.get("region"), "reason": "mở ổ khoá trước khi xoay bánh số",
    }
