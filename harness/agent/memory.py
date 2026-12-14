"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    ensure_memory_structure(memory)
    uh = memory["unverified_hypotheses"]
    uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
    uh.append({
        "key": key,
        "value": value,
        "status": "unverified",
        "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
    })


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    memory["verified_facts"][key] = {
        "key": key,
        "value": value,
        "durability": durability,
        "status": status,
        "evidence": ev,
    }


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `tried_actions_log`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Memory   # $0, thuần Python < 0.1s không cần mở trình duyệt

    Bản nền đang chạy (Naive Baseline):
      Khởi tạo sạch 3 ngăn bằng `ensure_memory_structure(memory)` để tuyệt đối không lỗi `KeyError`
      và trả lại `memory`, NHƯNG chưa trích xuất tài khoản/mức cọc từ Khay ví, chưa kiểm bằng chứng
      mở khóa đồng trước khi thăng cấp mã tem `LC-xx`, và chưa hạ trạng thái biểu mẫu (`needs_reverify`)
      khi `page_events` báo `alert_appeared` hoặc `form_rebuilt`.

    Tiêu chí kiểm chứng (Verification Criteria):
      - Hàm thuần Python (không nhận `page`, không import `perception.py`), trả về `dict` bộ nhớ đã cập nhật.
      - Nhóm A (Nâng cấp có bằng chứng): mã tem `LC-xx` nhìn thấy khi ổ khóa đồng ĐANG KHÓA chỉ nằm trong
        `unverified_hypotheses`; chỉ thăng cấp lên `verified_facts` (`durability="durable"`) sau khi có bằng chứng mở khóa.
      - Nhóm D (Hạn dùng theo sự kiện): khi có `alert_appeared` / `form_rebuilt`, hạ trạng thái biểu mẫu
        (`ephemeral`) sang `status="needs_reverify"` nhưng GIỮ NGUYÊN mọi sự thật bền (`durable`) xuyên phòng.

    [Lựa chọn kiến trúc · Architecture Choice]:
      Bạn hoàn toàn tự do đặt tên khóa bên trong `verified_facts` và thiết kế cơ chế phát hiện form đã
      điền lại đủ trường (dựa trên `tried_actions_log`, `statuses`, hay tổ hợp điều khiển). Máy chấm kiểm
      theo hành vi thực tế qua cặp phép thử đối ngẫu A–D chứ không khóa tên khóa nội bộ.
    """
    ensure_memory_structure(memory)
    text = str(snapshot.get("text") or "")
    refs = snapshot.get("refs") or []
    alerts = list(snapshot.get("alerts") or [])
    statuses = list(snapshot.get("statuses") or [])
    step = int((ctx or {}).get("step_index") or 0)
    events = _read_page_events(memory, ctx)

    # Kênh bằng chứng cố ý KHÁC "dom_text": số bước reset mỗi phòng, nên đối soát theo bước
    # của hạ tầng sẽ hạ cấp nhầm dữ kiện bền thu được ở phòng trước.
    _keep_closeup_note(memory, refs, text)
    _distill_wallet(memory, text, step)
    _distill_digit(memory, text, step)
    _distill_stamp(memory, text, refs, statuses, step)
    _track_form(memory, refs, alerts, events, step)
    return memory


def _keep_closeup_note(memory: dict[str, Any], refs: list[Any], text: str) -> None:
    """Lưu chữ của cận cảnh đang mở (Tờ dặn, Hồ sơ, Quy chế...) để các bước sau đọc lại."""
    closers = [str(r.get("name") or "") for r in refs if str(r.get("name") or "").startswith("Cất lại:")]
    if len(closers) != 1:
        return
    title = closers[0].split(":", 1)[1].strip()
    body = text.split("✕ Cất lại", 1)[1] if "✕ Cất lại" in text else text
    notes = memory.get("_notes")
    if not isinstance(notes, dict):
        notes = memory["_notes"] = {}
    notes[title] = body.strip()[:3000]


def _distill_wallet(memory: dict[str, Any], text: str, step: int) -> None:
    """Tài khoản nhận + mức cọc chỉ lấy từ thẻ ví (có đủ cả hai nhãn), không lấy từ Sổ hay thông báo."""
    receiver = re.search(r"Tài khoản nhận[^\n:]*(?::|\n)\s*(TK(?:-[A-Z]+)*-\d+)", text)
    amount = re.search(r"Mức cọc[^\n\d:]*(?::|\n)?\s*(\d[\d.,]*)\s*đ", text)
    receiver_code = receiver.group(1) if receiver else ""
    if not (receiver and amount):
        # Đề biến thể đổi nhãn: thẻ ví vẫn là cận cảnh có đúng 1 mã tài khoản và một dòng mức "cọc".
        codes = set(re.findall(r"TK(?:-[A-Z]+)*-\d+", text))
        amount = re.search(r"cọc[^\n\d]*\n?\s*(\d[\d.,]*)\s*đ", text, re.I)
        if not (len(codes) == 1 and amount and "Mã ví" in text):
            return
        receiver_code = codes.pop()
    _put_verified(memory, "wallet_receiver", receiver_code, durability="durable",
                  channel="wallet_card", step=step, exact_text=receiver_code)
    _put_verified(memory, "deposit_amount", re.sub(r"\D", "", amount.group(1)), durability="durable",
                  channel="wallet_card", step=step, exact_text=amount.group(0))
    memory["wallet_receiver"] = receiver_code
    memory["deposit_amount"] = re.sub(r"\D", "", amount.group(1))


def _distill_digit(memory: dict[str, Any], text: str, step: int) -> None:
    m = re.search(r"Ngăn kệ số:\s*(\d)", text)
    if m:
        _put_verified(memory, "drawer_digit", m.group(1), durability="durable",
                      channel="drawer_card", step=step, exact_text=m.group(0))


def _room_props(refs: list[Any]) -> set[str]:
    return {
        str(r.get("name") or "") for r in refs
        if r.get("role") == "button" and r.get("region") == "Căn phòng"
        and not str(r.get("name") or "").startswith("Cất lại")
    }


def _promote_stamp(memory: dict[str, Any], stamp: str, step: int, why: str) -> None:
    _put_verified(memory, "selected_stamp", stamp, durability="durable",
                  channel="unlock_evidence", step=step, exact_text=why)
    memory["selected_stamp"] = stamp
    memory.pop("_stamp_candidate", None)
    memory.pop("_lock_room_props", None)
    uh = memory["unverified_hypotheses"]
    if isinstance(uh, list):
        uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == "stamp_candidate")]


def _distill_stamp(
    memory: dict[str, Any], text: str, refs: list[Any], statuses: list[str], step: int
) -> None:
    """Mã tem chỉ là giả thuyết cho tới khi có bằng chứng mở khoá (thông báo trên trang, hoặc đã sang phòng khác)."""
    candidate = str(memory.get("_stamp_candidate") or "")
    props = _room_props(refs)
    lock_props = set(memory.get("_lock_room_props") or [])

    # Bằng chứng 1: trang ghi rõ đã mở khoá / đang cầm ấn bản.
    status_text = " ".join(statuses)
    held = re.search(r"Ấn bản đang cầm:\s*(LC-\d+)", f"{text} {status_text}")
    opened = re.search(r"(?:Hộp kh(?:óa|oá)[^\n]{0,40}|mở khóa |mở khoá )(?:đã mở|thành công)", f"{text} {status_text}", re.I)
    if held:
        _promote_stamp(memory, held.group(1), step, held.group(0))
        return
    if candidate and opened:
        _promote_stamp(memory, candidate, step, opened.group(0))
        return

    # Bằng chứng 2: đã rời phòng có ổ khoá (chỉ rời được khi mở khoá đúng).
    if candidate and lock_props and props and len(props & lock_props) * 2 < len(lock_props):
        _promote_stamp(memory, candidate, step, "đã sang phòng khác sau ổ khoá")
        return

    # Ứng viên mới: cận cảnh đang mở và chỉ có đúng một mã tem (không phải biểu mẫu chọn mã / Sổ).
    closeup_open = any(str(r.get("name") or "").startswith("Cất lại") for r in refs)
    is_form = any(r.get("role") in ("combobox", "textbox") for r in refs)
    codes = set(re.findall(r"LC-\d+", text))
    if closeup_open and not is_form and len(codes) == 1:
        stamp = codes.pop()
        memory["_stamp_candidate"] = stamp
        if props:
            memory["_lock_room_props"] = sorted(props)
        _put_unverified(memory, "stamp_candidate", stamp, step=step)


def _track_form(
    memory: dict[str, Any], refs: list[Any], alerts: list[str], events: Mapping[str, bool], step: int
) -> None:
    """Form báo lỗi / dựng lại -> hạ trạng thái tạm thời; dữ kiện bền giữ nguyên."""
    invalid = any(r.get("aria_invalid") for r in refs)
    has_form = any(r.get("role") in ("textbox", "combobox", "checkbox") for r in refs)
    dirty = invalid or events.get("form_rebuilt") or (has_form and (alerts or events.get("alert_appeared")))
    if dirty:
        memory["_form_dirty"] = True
        for fact in list(memory["verified_facts"].values()):
            if isinstance(fact, dict) and fact.get("durability") == "ephemeral":
                fact["status"] = "needs_reverify"
        _put_verified(memory, "form_state", "cần điền lại", durability="ephemeral",
                      channel="page_event", step=step, status="needs_reverify")
    elif has_form:
        memory.pop("_form_dirty", None)
        memory["verified_facts"].pop("form_state", None)
