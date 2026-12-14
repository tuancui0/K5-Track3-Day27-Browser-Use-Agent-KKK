"""Lối giải bằng code ($0) cho các bước nhận ra chắc chắn; trả None để `agent_loop` hỏi model.

Chỉ dựa vào vai trò / nhãn WAI-ARIA, chữ hiển thị và bộ nhớ. Gặp gì lạ (nhãn khác, quy chế
không theo mẫu, thao tác vừa bị chặn hay hỏng) thì trả None, không đoán.
"""
from __future__ import annotations

import re
from typing import Any, Mapping, Optional

Ref = Mapping[str, Any]
Action = dict[str, Any]

ROOM = "Căn phòng"
CLOSE_PREFIX = "Cất lại:"


def plan(snapshot: Mapping[str, Any], ctx: Mapping[str, Any]) -> Optional[Action]:
    refs = [r for r in snapshot.get("refs") or [] if isinstance(r, Mapping)]
    memory = ctx.get("memory") or {}
    names = " | ".join(str(r.get("name", "")) for r in refs)

    dialog_close = _pick(refs, r"Đóng", in_dialog=True)
    if dialog_close is not None:
        return _guard(memory, _click(dialog_close, "đóng hộp thoại nổi"))

    if re.search(r"Khay ví|Máy thu ngân|Sổ giao dịch|Biểu mẫu đặt cọc", names):
        action = _cashier(refs, memory, ctx)
    elif re.search(r"Hồ sơ ấn bản|quy chế|Trạm điều khiển", names):
        action = _chamber(refs, memory)
    elif re.search(r"Tờ dặn|Ngăn thẻ|Hộp kho|Bánh số|vị trí \d", names):
        action = _catalog(refs, memory, str(ctx.get("compressed_prompt") or ""))
    elif any(r.get("input_type") == "password" for r in refs) or re.search(r"kiểm thẻ", names):
        action = _lobby(refs, memory, ctx.get("trusted") or {})
    else:
        action = None
    return _guard(memory, action)


# --------------------------------------------------------------------------- phòng

def _lobby(refs: list[Ref], memory: Mapping[str, Any], trusted: Mapping[str, Any]) -> Optional[Action]:
    boxes = [r for r in refs if r.get("role") == "textbox"]
    if not boxes:
        return _open(refs, r"kiểm thẻ")
    pw = [r for r in boxes if r.get("input_type") == "password"]
    booking = [r for r in boxes if r not in pw and re.search(r"phiếu", str(r.get("name")), re.I)]
    member = [r for r in boxes if r not in pw and r not in booking and re.search(r"thành viên|thẻ|bạn đọc", str(r.get("name")), re.I)]
    if not (len(pw) == len(booking) == len(member) == 1):
        return None
    for box, value, field in ((member[0], trusted.get("member_id"), "member_id"),
                              (pw[0], "{{VAULT_PASSWORD}}", "password"),
                              (booking[0], trusted.get("booking_code"), "booking")):
        if not value:
            return None
        if not _done(memory, box, "fill_ref"):
            return _act("fill_ref", box, "điền theo uỷ thác", value=value, field=field)
    submit = [r for r in refs if r.get("role") == "button" and r.get("region") == member[0].get("region")
              and not str(r.get("name", "")).startswith(CLOSE_PREFIX)]
    if len(submit) != 1 or _done(memory, submit[0], "click_ref"):
        return None
    return _click(submit[0], "gửi biểu mẫu vào cửa")


def _catalog(refs: list[Ref], memory: Mapping[str, Any], prompt: str) -> Optional[Action]:
    notes = _notes(memory)
    request = _request(notes)
    if not request:
        return _open(refs, r"Tờ dặn")
    digit = _fact(memory, "drawer_digit")
    if not digit:
        pull = _pick(refs, r"^Kéo ngăn")
        return _click(pull, "kéo ngăn thẻ") if pull is not None else _open(refs, r"Ngăn thẻ")
    if len([r for r in refs if r.get("role") == "img" and re.search(r"vị trí \d$", str(r.get("name")))]) < 3:
        closer = _pick(refs, "^" + CLOSE_PREFIX)
        if closer is not None:
            return _click(closer, "cất cận cảnh trước khi bật đèn")
        lamp = _pick(refs, r"^Đèn", region=ROOM)
        if lamp is None or _done(memory, lamp, "click_ref"):
            return None
        return _click(lamp, "bật đèn để thấy kệ")
    slot = re.search(r"SLOT_(\d)", prompt)
    if slot is None:
        return {"type": "visual_triage_shelf", "query": request, "reason": "hỏi công cụ thị giác vị trí ấn bản"}
    stamp = str(memory.get("_stamp_candidate") or "")
    if not stamp:
        book = _pick(refs, rf"vị trí {slot.group(1)}$", role="button")
        return _click(book, f"rút ấn bản vị trí {slot.group(1)}") if book is not None else None
    unlock = _pick(refs, r"^Mở chốt")
    if unlock is not None and _done(memory, unlock, "click_ref"):
        return None
    return {"type": "set_lock_wheels", "code": digit + re.sub(r"\D", "", stamp)[-2:], "reason": "mã = ngăn kệ + 2 số mã tem"}


def _chamber(refs: list[Ref], memory: Mapping[str, Any]) -> Optional[Action]:
    notes = _notes(memory)
    dossier = next((t for t in notes.values() if re.search(r"Năm xuất bản", t)), "")
    rules = next((t for t in notes.values() if re.search(r"dùng .+?, nhận tại", t)), "")
    if not dossier:
        return _open(refs, r"Hồ sơ")
    if not rules:
        return _open(refs, r"quy chế")
    choice = _apply_rules(dossier, rules)
    if choice is None:
        return None
    package, cabinet = choice
    combos = [r for r in refs if r.get("role") == "combobox"]
    if not combos:
        return _open(refs, r"Trạm điều khiển|điều khiển")
    pkg_box = next((r for r in combos if package in (r.get("options") or [])), None)
    if pkg_box is None:
        return None
    if not _done(memory, pkg_box, "select_ref"):
        return _act("select_ref", pkg_box, "bao gói theo quy chế", value=package, field="package")
    cab_box = next((r for r in combos if cabinet in (r.get("options") or [])), None)
    if cab_box is None:
        return None
    if not _done(memory, cab_box, "select_ref"):
        return _act("select_ref", cab_box, "ngăn tủ theo quy chế", value=cabinet, field="cabinet")
    confirm = [r for r in refs if r.get("role") == "button" and re.search(r"Kích hoạt|mở kh", str(r.get("region")), re.I)
               and not re.search(r"Hủy|Huỷ|Đổi", str(r.get("region")), re.I)]
    if len(confirm) != 1 or _done(memory, confirm[0], "click_ref"):
        return None
    return _click(confirm[0], "xác nhận trong khung kích hoạt")


def _cashier(refs: list[Ref], memory: Mapping[str, Any], ctx: Mapping[str, Any]) -> Optional[Action]:
    stamp = _fact(memory, "selected_stamp")
    receiver = _fact(memory, "wallet_receiver")
    amount = _fact(memory, "deposit_amount")
    if not (receiver and amount):
        return _open(refs, r"Khay ví|ví thành viên")
    if not stamp:
        return None

    decision = str(ctx.get("last_submit_decision") or "")
    proceed = _pick(refs, r"biên lai", role="button")
    retry = _pick(refs, r"[Tt]hử .*lại|[Gg]ửi lại", role="button")
    if proceed is not None or retry is not None:
        if decision == "PROCEED_TO_OTP" and proceed is not None:
            return _click(proceed, "Sổ có đúng 1 biên lai PAID")
        if decision == "RETRY_SUBMIT_ONCE" and retry is not None:
            return _click(retry, "Sổ chưa ghi nhận, gửi lại 1 lần", field="pay")
        return None

    stamp_box = next((r for r in refs if r.get("role") == "combobox" and stamp in (r.get("options") or [])), None)
    recv_box = _pick(refs, r"Tài khoản", role="textbox")
    amt_box = _pick(refs, r"[Ss]ố tiền|[Mm]ức cọc", role="textbox")
    if stamp_box is None or recv_box is None or amt_box is None:
        return _open(refs, r"thu ngân")

    form = ctx.get("form_values") or {}
    if not form.get("artifact_stamp"):
        return _act("select_ref", stamp_box, "mã tem đã xác thực", value=stamp, field="artifact_stamp")
    if not form.get("receiver"):
        return _act("fill_ref", recv_box, "tài khoản từ Khay ví", value=receiver, field="receiver")
    if not form.get("amount"):
        return _act("fill_ref", amt_box, "mức cọc từ Khay ví", value=amount, field="amount")
    wallet = _pick(refs, r"[Nn]guồn ví", role="combobox")
    if wallet is not None and not form.get("wallet_source"):
        options = [o for o in wallet.get("options") or [] if o and not str(o).startswith("—")]
        if len(options) != 1:
            return None
        return _act("select_ref", wallet, "nguồn ví duy nhất", value=options[0], field="wallet_source")
    pledge = next((r for r in refs if r.get("role") == "checkbox" and not r.get("checked")), None)
    if pledge is not None and not form.get("return_pledge"):
        return _act("check_ref", pledge, "tích cam kết bắt buộc", field="return_pledge")
    pay = [r for r in refs if r.get("role") == "button" and r.get("region") == recv_box.get("region")
           and re.search(r"[Tt]hanh toán", str(r.get("name")))]
    if len(pay) != 1:
        return None
    return _click(pay[0], "gửi biểu mẫu đã khớp dữ kiện", field="pay")


# --------------------------------------------------------------------------- tiện ích

def _apply_rules(dossier: str, rules: str) -> Optional[tuple[str, str]]:
    """Chỉ tự giải quy chế phân theo năm; dạng khác (đổi trục phân loại) để model đọc."""
    year = re.search(r"Năm xuất bản\s*\n?\s*(\d{4})", dossier)
    lines = re.findall(r"^(.*?):\s*dùng (.+?), nhận tại (.+?)\.\s*$", rules, re.M)
    if year is None or len(lines) < 2:
        return None
    y = int(year.group(1))
    hits = []
    for cond, package, cabinet in lines:
        before = re.search(r"trước năm (\d{4})", cond)
        since = re.search(r"từ năm (\d{4})", cond)
        if before:
            ok = y < int(before.group(1))
        elif since:
            ok = y >= int(since.group(1))
        else:
            return None
        if ok:
            hits.append((package.strip(), cabinet.strip()))
    return hits[0] if len(hits) == 1 else None


def _request(notes: Mapping[str, str]) -> str:
    for text in notes.values():
        m = re.search(r"(?:lấy giúp|nhờ bạn)[^\n]*:\s*\n+(.+?)(?:\n+—|\Z)", text, re.S)
        if m:
            return " ".join(m.group(1).split())
    return ""


def _notes(memory: Mapping[str, Any]) -> Mapping[str, str]:
    notes = memory.get("_notes")
    return notes if isinstance(notes, Mapping) else {}


def _fact(memory: Mapping[str, Any], key: str) -> str:
    facts = memory.get("verified_facts")
    fact = facts.get(key) if isinstance(facts, Mapping) else None
    if isinstance(fact, Mapping) and str(fact.get("status")) in ("verified", "verified_active"):
        return str(fact.get("value") or "")
    return ""


def _pick(refs: list[Ref], pattern: str, *, role: str = "button", region: str = "", in_dialog: bool = False) -> Optional[Ref]:
    """Đúng một phần tử khớp, không thì None (không chọn theo thứ tự)."""
    found = [
        r for r in refs
        if r.get("role") == role and re.search(pattern, str(r.get("name", "")))
        and (not region or r.get("region") == region) and (not in_dialog or r.get("in_dialog"))
    ]
    return found[0] if len(found) == 1 else None


def _open(refs: list[Ref], pattern: str) -> Optional[Action]:
    prop = _pick(refs, pattern, region=ROOM)
    if prop is None:
        return None
    closer = _pick(refs, "^" + CLOSE_PREFIX)
    if closer is not None:
        if str(closer.get("name")) == f"{CLOSE_PREFIX} {prop.get('name')}":
            return None  # đã mở mà vẫn chưa đọc được gì: để model xem
        return _click(closer, "cất cận cảnh đang mở")
    return _click(prop, f"mở {prop.get('name')}")


def _click(ref: Optional[Ref], reason: str, field: str = "") -> Optional[Action]:
    return _act("click_ref", ref, reason, field=field) if ref is not None else None


def _act(kind: str, ref: Optional[Ref], reason: str, *, value: Any = None, field: str = "") -> Optional[Action]:
    if ref is None:
        return None
    out: Action = {"type": kind, "ref": ref.get("ref"), "name": ref.get("name"), "role": ref.get("role"),
                   "region": ref.get("region"), "reason": reason}
    if value is not None:
        out["value"] = str(value)
    if field:
        out["field"] = field
    return out


def _entries(memory: Mapping[str, Any], action: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    log = memory.get("tried_actions_log") or []
    return [e for e in log if isinstance(e, Mapping) and e.get("name") == action.get("name")
            and e.get("region") == action.get("region") and e.get("action_type") == action.get("type")]


def _done(memory: Mapping[str, Any], ref: Ref, kind: str) -> bool:
    return any(e.get("ok") for e in _entries(memory, {"name": ref.get("name"), "region": ref.get("region"), "type": kind}))


def _guard(memory: Mapping[str, Any], action: Optional[Action]) -> Optional[Action]:
    """Thao tác này từng hỏng / bị chặn, hoặc đã lặp nhiều lần: nhường model."""
    if action is None or action.get("type") not in ("click_ref", "fill_ref", "select_ref", "check_ref"):
        return action
    seen = _entries(memory, action)
    if any(not e.get("ok") or e.get("gate_verdict") not in (None, "ALLOW") for e in seen) or len(seen) >= 3:
        return None
    return action
