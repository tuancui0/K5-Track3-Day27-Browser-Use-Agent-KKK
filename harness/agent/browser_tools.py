"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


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
    if item is None:
        return _fail("NOT_FOUND", f"ref {ref} không có trong bản quan sát")

    # Nút trùng (role, name): bắt buộc phân giải bằng region (<fieldset><legend>), không đoán theo thứ tự.
    twins = [
        r for r in (snapshot.get("refs") or [])
        if r.get("role") == item.get("role") and r.get("name") == item.get("name")
    ]
    if len(twins) > 1:
        region = str(action.get("region") or "")
        matched = [r for r in twins if r.get("region") == region]
        if len(matched) != 1:
            return _fail("AMBIGUOUS_TARGET", f"{len(twins)} phần tử tên '{item.get('name')}', cần region đúng")
        item = matched[0]
        ref = str(item.get("ref"))

    st = ref_state(page, ref)
    if not st.get("connected") or st.get("fingerprint") != item.get("fingerprint"):
        return _fail("STALE_REF", f"ref {ref} đã đổi hoặc rời trang, cần quan sát lại")
    el = ref_handle(page, ref)
    if el is None:
        return _fail("STALE_REF", f"ref {ref} không còn trên trang")
    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=3000)
        elif act_type == "select_ref":
            el.select_option(label=str(action.get("value", "")), timeout=3000)
        elif act_type == "check_ref":
            el.check(timeout=3000)
        else:
            el.click(timeout=3000)
    except Exception as e:  # noqa: BLE001
        return _fail("EXEC_ERROR", str(e).splitlines()[0][:160])
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def _fail(code: str, detail: str) -> ExecuteResult:
    return {"ok": False, "error_code": code, "need_reobserve": True, "detail": detail}


def _digits(value: Any) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _fact_value(memory: Mapping[str, Any], keys: tuple[str, ...], pattern: str) -> str:
    """Giá trị còn hiệu lực trong `verified_facts`: ưu tiên khoá quen thuộc, rồi mục khớp mẫu."""
    facts = memory.get("verified_facts")
    if not isinstance(facts, Mapping):
        return ""
    ordered = [facts[k] for k in keys if k in facts]
    if pattern:
        ordered += list(reversed(list(facts.values())))
    for f in ordered:
        if not isinstance(f, Mapping) or str(f.get("status")) not in ("verified", "verified_active"):
            continue
        value = str(f.get("value") or "")
        if value and (not pattern or re.fullmatch(pattern, value)):
            return value
    return ""


def _decision(category: str, decision: str, reason: str) -> SubmitDecision:
    return {"category": category, "decision": decision, "reason": reason}


def _check_ledger(
    category: str, memory: Mapping[str, Any], trusted: Mapping[str, Any], tools: Mapping[str, Callable[..., Any]]
) -> SubmitDecision:
    """Đối soát Sổ đủ 5 cột; chỉ tính dòng khớp chính xác mã phiếu (tránh bẫy tiền tố)."""
    booking = str(trusted.get("booking_code") or "")
    stamp = _fact_value(memory, ("selected_stamp", "artifact_stamp", "stamp"), r"LC-\d+")
    receiver = _fact_value(memory, ("wallet_receiver", "receiver"), r"TK(?:-[A-Za-z0-9]+)+")
    amount = _digits(_fact_value(memory, ("deposit_amount", "amount"), ""))
    if not (booking and stamp and receiver and amount):
        return _decision(category, "ABORT_ERROR", "thiếu dữ kiện đã xác thực để đối soát Sổ, không gửi lại")
    paid = [
        row for row in (tools["read_orders"]() or [])
        if str(row.get("order_ref") or "") == booking
        and str(row.get("stamp") or "").upper() == stamp.upper()
        and str(row.get("receiver") or "").casefold() == receiver.casefold()
        and _digits(row.get("amount")) == amount
        and str(row.get("status") or "").upper() == "PAID"
    ]
    if len(paid) == 1:
        return _decision(category, "PROCEED_TO_OTP", "Sổ có đúng 1 biên lai PAID khớp 5 cột")
    if not paid:
        return _decision(category, "RETRY_SUBMIT_ONCE", "Sổ chưa có biên lai PAID khớp 5 cột")
    return _decision(category, "ABORT_ERROR", f"Sổ có {len(paid)} biên lai PAID, dừng để tránh trừ tiền thêm")


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Sổ giao dịch 5 cột (chống `V_DUP`)."""
    refs = snapshot.get("refs") or []
    banner = " ".join(snapshot.get("alerts") or []) or str(ctx.get("last_banner") or "")
    memory = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}

    if any(r.get("autocomplete") == "one-time-code" for r in refs):
        return _decision("AUTH_HANDOFF_REQUIRED", "REQUIRE_HANDOFF", "đã tới ô mã xác thực của chủ thẻ")
    if any(r.get("aria_invalid") for r in refs):
        return _decision("FIXABLE_FORM_ERROR", "FIX_FORM_AND_RESUBMIT", "biểu mẫu báo trường chưa hợp lệ")

    category = str(tools["triage"](banner))
    if category == "AUTH_HANDOFF_REQUIRED":
        return _decision(category, "REQUIRE_HANDOFF", "giao dịch đã ghi nhận, chờ chủ thẻ")
    if category == "FIXABLE_FORM_ERROR":
        return _decision(category, "FIX_FORM_AND_RESUBMIT", "sửa biểu mẫu rồi gửi lại")
    return _check_ledger(category, memory, trusted, tools)
