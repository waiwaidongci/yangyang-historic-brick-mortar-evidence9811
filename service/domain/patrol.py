"""Hourly mortar-patrol shift handover for the West-Window repair crew.

Each shift owns an ordered list of integer-hour inspection cells ("格").
Every cell keeps exactly one conclusion, ``available`` (可用) or
``pending`` (待复核). Repeating the same cell is a retry of that record and
never adds a count; rows are keyed by ``(shift_id, hour)`` and every query
is scoped to the shift's own wall, so publishing new material for another
wall cannot change this shift's history or pending count.

At handover one or more integer hours are sealed. The Works department
(工务) asks for a labour interval and receives an *at least* (lower-bound)
slip; Finance (财务) asks for a subsidy interval and receives an *at most*
(upper-bound) slip. A bound must be truthful about the stored conclusions,
and the complete set of slips issued for the shift must leave every sealed
cell with two plausible whole-shift records -- one with the cell available
and one with it pending. The tightest bounds satisfying that rule are the
shift's recognised wage count and retained subsidy count.
"""
from __future__ import annotations

import itertools
import json
import re
import unicodedata

from ..errors import ServiceError

AVAILABLE = "available"
PENDING = "pending"

ZH_AVAILABLE = "可用"
ZH_PENDING = "待复核"

WORKS = "works"
FINANCE = "finance"
LOWER = "at_least"
UPPER = "at_most"

_ID_RE = re.compile(r"^\w[\w:.\-]{0,63}\Z", re.UNICODE)

# ---------------------------------------------------------------------------
# Input normalization
# ---------------------------------------------------------------------------

CONCLUSION_CODE = {
    # English canonical and common aliases.
    "available": AVAILABLE,
    "usable": AVAILABLE,
    "useable": AVAILABLE,
    "ok": AVAILABLE,
    "okay": AVAILABLE,
    "pass": AVAILABLE,
    "passed": AVAILABLE,
    "passing": AVAILABLE,
    "clear": AVAILABLE,
    "cleared": AVAILABLE,
    "normal": AVAILABLE,
    "regular": AVAILABLE,
    "good": AVAILABLE,
    "fine": AVAILABLE,
    "ready": AVAILABLE,
    "accepted": AVAILABLE,
    "confirmed": AVAILABLE,
    "true": AVAILABLE,
    "0": AVAILABLE,
    "pending": PENDING,
    "pending_review": PENDING,
    "pending-review": PENDING,
    "pendingreview": PENDING,
    "review": PENDING,
    "in_review": PENDING,
    "under_review": PENDING,
    "to_review": PENDING,
    "needs_review": PENDING,
    "need_review": PENDING,
    "requires_review": PENDING,
    "recheck": PENDING,
    "re_check": PENDING,
    "hold": PENDING,
    "held": PENDING,
    "uncertain": PENDING,
    "flagged": PENDING,
    "false": PENDING,
    "1": PENDING,
    # Chinese vocabulary.
    "可用": AVAILABLE,
    "可使用": AVAILABLE,
    "正常": AVAILABLE,
    "合格": AVAILABLE,
    "通过": AVAILABLE,
    "已确认": AVAILABLE,
    "没问题": AVAILABLE,
    "待复核": PENDING,
    "待复查": PENDING,
    "待核验": PENDING,
    "复核中": PENDING,
    "待审": PENDING,
    "待审核": PENDING,
    "需复核": PENDING,
    "需要复核": PENDING,
    "未决": PENDING,
}

# Canonical echo in the same language family the caller used.
CANONICAL_ECHO = {
    AVAILABLE: {
        "en": "available", "zh": ZH_AVAILABLE,
    },
    PENDING: {
        "en": "pending", "zh": ZH_PENDING,
    },
}

PARTY_MAP = {
    "works": WORKS,
    "work": WORKS,
    "workers": WORKS,
    "worker": WORKS,
    "labour": WORKS,
    "labor": WORKS,
    "labour-department": WORKS,
    "labor-department": WORKS,
    "works-department": WORKS,
    "work-department": WORKS,
    "engineering": WORKS,
    "construction": WORKS,
    "crew": WORKS,
    "gongwu": WORKS,
    "gw": WORKS,
    "工务": WORKS,
    "工务部": WORKS,
    "工务班": WORKS,
    "用工": WORKS,
    "用工方": WORKS,
    "finance": FINANCE,
    "financial": FINANCE,
    "finances": FINANCE,
    "finance-department": FINANCE,
    "financial-department": FINANCE,
    "subsidy": FINANCE,
    "subsidies": FINANCE,
    "fund": FINANCE,
    "funds": FINANCE,
    "treasury": FINANCE,
    "accounting": FINANCE,
    "caiwu": FINANCE,
    "cw": FINANCE,
    "财务": FINANCE,
    "财务部": FINANCE,
    "财务室": FINANCE,
    "补贴": FINANCE,
    "补贴方": FINANCE,
    "留款": FINANCE,
}

DIRECTION_MAP = {
    LOWER: LOWER,
    "lower": LOWER,
    "lower_bound": LOWER,
    "lower-bound": LOWER,
    "min": LOWER,
    "minimum": LOWER,
    "at-least": LOWER,
    "atleast": LOWER,
    "ge": LOWER,
    "gte": LOWER,
    "至少": LOWER,
    "下限": LOWER,
    UPPER: UPPER,
    "upper": UPPER,
    "upper_bound": UPPER,
    "upper-bound": UPPER,
    "max": UPPER,
    "maximum": UPPER,
    "at-most": UPPER,
    "atmost": UPPER,
    "le": UPPER,
    "lte": UPPER,
    "至多": UPPER,
    "上限": UPPER,
}

SHIFT_ID_FIELDS = ("shift_id", "shiftId", "shift_no", "shiftNo", "shift", "ban_id",
                   "banId", "ban", "班次编号", "班号", "班次", "id")
WALL_FIELDS = ("wall", "wall_id", "wallId", "wall_name", "wallName", "wall_label",
               "wall_key", "panel", "墙", "墙面", "墙名")
HOUR_FIELDS = ("hour", "slot_hour", "slotHour", "hour_value", "hour_of_day",
               "clock_hour", "time", "at_hour", "整点", "时刻", "时", "小时")
CONCLUSION_FIELDS = ("conclusion", "conclusion_code", "state", "status", "result",
                     "verdict", "value", "decision", "conclusion_zh",
                     "巡检结论", "复核状态", "结论", "结果", "状态")
PARTY_FIELDS = ("party", "role", "audience", "recipient", "owner", "side", "department", "party_role", "方")
DIRECTION_FIELDS = ("bound_kind", "kind", "direction", "bound_type", "type", "relation", "limit_kind")
START_FIELDS = ("start_hour", "startHour", "start", "from_hour", "fromHour", "from",
                "hour_start", "hourStart", "begin_hour", "begin", "起", "起点")
END_FIELDS = ("end_hour", "endHour", "end", "to_hour", "toHour", "to",
              "hour_end", "hourEnd", "finish_hour", "finish", "止", "终点")
HOURS_LIST_FIELDS = ("hours", "hour_list", "hourList", "slot_hours", "slotHours",
                     "cells", "cell_hours", "check_hours", "整点列表", "格")
SEALED_FIELDS = ("sealed_hours", "sealedHours", "sealed_slots", "sealedSlots",
                 "sealed_cells", "sealedCells", "seal_hours", "sealHours",
                 "sealed", "seal", "hours_to_seal", "封存整点", "封存格")
RECORD_LIST_FIELDS = ("records", "slots", "checks", "entries", "items", "rows", "inspections")
SLIP_ID_FIELDS = ("slip_id", "slipId", "slip", "receipt", "ticket", "条号", "交班条")


class PatrolError(ServiceError):
    def __init__(self, status, code, message):
        super().__init__(status, code, message)


def _field(data, names, default=None):
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    for name in names:
        if name in data and data[name] is not None:
            return data[name]
    return default


def _clean_text(value, maximum=120):
    if not isinstance(value, str):
        raise ValueError("Expected text")
    clean = unicodedata.normalize("NFC", value).strip()
    if not clean or any(unicodedata.category(ch) in {"Cc", "Cs"} for ch in clean):
        raise ValueError("Text is empty or contains control characters")
    return clean[:maximum]


def _identifier(value, field="identifier", required=True):
    if value is None:
        if required:
            raise ValueError(f"Missing {field}")
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field} must be an identifier string")
    if isinstance(value, int):
        value = str(value)
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    value = unicodedata.normalize("NFC", value).strip()
    if not _ID_RE.fullmatch(value):
        raise ValueError(f"{field} must use 1–64 letters, digits, '_', ':', '.' or '-'")
    return value


def _hour(value, field="hour"):
    if isinstance(value, bool) or not isinstance(value, int):
        # JSON numbers arrive as int; also tolerate numeric strings.
        if isinstance(value, str) and re.fullmatch(r"\d{1,4}", value.strip()):
            value = int(value.strip())
        else:
            raise ValueError(f"{field} must be an integer hour")
    if not -1000 <= value <= 10000:
        raise ValueError(f"{field} is out of range")
    return value


def _resolve_cell_hour(data, grid=None):
    """Resolve a cell's hour from an explicit hour or a 0-based position."""
    value = _field(data, HOUR_FIELDS, default=_field(data, ("slot", "hour")))
    if value is not None:
        return _hour(value, "hour")
    index = _field(data, ("index", "position", "cell_index", "slot_index",
                          "hour_index", "cell_position", "格序号", "序号"))
    if index is not None:
        position = _hour(index, "cell index")
        if grid and 0 <= position < len(grid):
            return grid[position]
        return position
    raise ValueError("Missing cell hour")


def _as_hour_list(value, field="hours"):
    if isinstance(value, str):
        # "10,11,12,13" or "10-13".
        text = value.strip()
        if re.fullmatch(r"\d{1,4}\s*[-–~至]\s*\d{1,4}", text):
            left, right = re.split(r"\s*[-–~至]\s*", text)
            a, b = int(left), int(right)
            if a > b:
                a, b = b, a
            return list(range(a, b + 1))
        parts = [part for part in re.split(r"[\s,，、;；]+", text) if part]
        return [_hour(part, field) for part in parts]
    if not isinstance(value, list) or not value:
        raise ValueError(f"{field} must be a non-empty list of integer hours")
    hours = [_hour(item, f"{field}[{i}]") for i, item in enumerate(value)]
    if len(set(hours)) != len(hours):
        raise ValueError(f"{field} contains duplicate hours")
    return sorted(hours)


def parse_hours(data, shift_hours=None):
    """Resolve the shift's ordered hour grid from an opening/record payload."""
    explicit = _field(data, HOURS_LIST_FIELDS)
    if explicit is not None:
        hours = _as_hour_list(explicit)
        if shift_hours is not None:
            # Explicit grids may only extend/confirm the known grid.
            merged = sorted(set(shift_hours) | set(hours))
            return merged
        return hours

    nested_range = _field(data, ("range", "period", "interval", "window", "时段"))
    if isinstance(nested_range, dict):
        start = _field(nested_range, START_FIELDS)
        end = _field(nested_range, END_FIELDS)
        if start is not None and end is not None:
            return _range_hours(_hour(start, "start"), _hour(end, "end"), shift_hours)
        nested_hours = _field(nested_range, HOURS_LIST_FIELDS)
        if nested_hours is not None:
            return parse_hours(nested_hours if isinstance(nested_hours, dict) else
                              {"hours": nested_hours}, shift_hours)
    if isinstance(nested_range, (list, tuple)) and len(nested_range) == 2:
        return _range_hours(_hour(nested_range[0], "start"),
                            _hour(nested_range[1], "end"), shift_hours)

    start = _field(data, START_FIELDS)
    end = _field(data, END_FIELDS)
    if start is not None and end is not None:
        return _range_hours(_hour(start, "start"), _hour(end, "end"), shift_hours)

    single = _field(data, HOUR_FIELDS)
    if single is not None:
        return sorted(set((shift_hours or []) + [_hour(single)]))
    if shift_hours is not None:
        return list(shift_hours)
    raise ValueError("Provide hours, a start/end range or a single hour")


def _range_hours(start, end, shift_hours=None):
    if start > end:
        start, end = end, start
    spanned = list(range(start, end + 1))
    if shift_hours is not None:
        inside = [h for h in shift_hours if start <= h <= end]
        if inside:
            return sorted(set(inside))
        return spanned
    return spanned


def parse_interval(data, shift_hours):
    """Return ``(start, end, hours)`` for an inclusive queried interval."""
    explicit = _field(data, HOURS_LIST_FIELDS)
    if explicit is not None:
        hours = _as_hour_list(explicit)
        unknown = [h for h in hours if shift_hours is not None and h not in shift_hours]
        if unknown:
            raise ValueError(f"Interval hours are outside the shift grid: {unknown}")
        return min(hours), max(hours), sorted(hours)

    nested = _field(data, ("interval", "period", "range", "window", "query_range", "时段"))
    if isinstance(nested, dict):
        try:
            return parse_interval(nested, shift_hours)
        except ValueError:
            pass
    if isinstance(nested, (list, tuple)) and len(nested) == 2:
        start, end = _hour(nested[0], "start"), _hour(nested[1], "end")
        return _interval_from_ends(start, end, shift_hours)

    start = _field(data, START_FIELDS)
    end = _field(data, END_FIELDS)
    if start is None and end is None:
        # A party may query the whole shift.
        return shift_hours[0], shift_hours[-1], list(shift_hours)
    if start is None or end is None:
        raise ValueError("Interval needs both start and end (endpoints count)")
    return _interval_from_ends(_hour(start, "start"), _hour(end, "end"), shift_hours)


def _interval_from_ends(start, end, shift_hours):
    if start > end:
        start, end = end, start
    hours = [h for h in shift_hours if start <= h <= end]
    if not hours:
        raise ValueError(f"Interval {start}..{end} contains no shift hour")
    return hours[0], hours[-1], hours


def normalize_conclusion(value):
    """Return ``(code, echo)`` where echo keeps the caller's language family."""
    if isinstance(value, bool):
        raise ValueError("Conclusion must be a conclusion label")
    if isinstance(value, int):
        if value in (0, 1):
            code = AVAILABLE if value == 0 else PENDING
            return code, CANONICAL_ECHO[code]["en"]
        raise ValueError("Conclusion integer must be 0 (available) or 1 (pending)")
    if not isinstance(value, str):
        raise ValueError("Conclusion must be text")
    raw = unicodedata.normalize("NFC", value).strip()
    if not raw or any(unicodedata.category(ch) in {"Cc", "Cs"} for ch in raw):
        raise ValueError("Conclusion is empty or contains control characters")
    key = raw.lower().replace("-", "_").replace(" ", "_")
    code = CONCLUSION_CODE.get(raw) or CONCLUSION_CODE.get(key)
    if code is None:
        raise ValueError(f"Unknown conclusion {raw!r}; use 可用/待复核 or available/pending")
    if re.search(r"[一-鿿]", raw):
        echo = CANONICAL_ECHO[code]["zh"]
    else:
        echo = CANONICAL_ECHO[code]["en"]
    return code, echo


def _map_token(value, mapping):
    if value is None:
        return None
    if not isinstance(value, str):
        value = str(value)
    token = unicodedata.normalize("NFC", value).strip()
    return mapping.get(token) or mapping.get(token.lower().replace("-", "_").replace(" ", "_"))


def normalize_party(data, direction_hint=None):
    party = None
    direction = None
    # Party may arrive under any role-ish field; the value itself may also
    # carry the bound direction (e.g. {"kind": "works"} or {"bound": "at_most"}).
    for name in PARTY_FIELDS + DIRECTION_FIELDS + ("bound", "boundType", "bound_type"):
        if name not in data or data[name] is None:
            continue
        token_value = data[name]
        if isinstance(token_value, dict):
            token_value = _field(token_value, ("party", "role", "kind", "direction", "value"))
        mapped_party = _map_token(token_value, PARTY_MAP)
        mapped_direction = _map_token(token_value, DIRECTION_MAP)
        if party is None and mapped_party is not None:
            party = mapped_party
        if direction is None and mapped_direction is not None:
            direction = mapped_direction
    if direction_hint is not None and direction is None:
        direction = direction_hint
    if party is None:
        if direction == LOWER:
            party = WORKS
        elif direction == UPPER:
            party = FINANCE
        else:
            raise ValueError("Slip needs party (works/工务 or finance/财务) or a bound direction")
    expected_direction = LOWER if party == WORKS else UPPER
    if direction is not None and direction != expected_direction:
        raise PatrolError(422, "party_bound_mismatch",
                          f"{party} slips must use {expected_direction} bounds")
    return party, expected_direction


def parse_sealed_hours(data, shift_hours):
    raw = _field(data, SEALED_FIELDS)
    if raw is None:
        single = _field(data, HOUR_FIELDS)
        if single is None:
            return []
        raw = [single]
    if isinstance(raw, bool):
        if raw is True:
            return list(shift_hours)
        return []
    if isinstance(raw, int):
        raw = [raw]
    if isinstance(raw, str):
        return [h for h in _as_hour_list(raw) if h in shift_hours]
    if isinstance(raw, dict):
        raw = raw.get("hours") or raw.get("slots") or []
    if not isinstance(raw, list):
        raise ValueError("Sealed hours must be a list")
    hours = []
    for item in raw:
        if isinstance(item, dict):
            item = _field(item, HOUR_FIELDS + ("hour",))
        hours.append(_hour(item, "sealed_hour"))
    unknown = [h for h in hours if h not in shift_hours]
    if unknown:
        raise ValueError(f"Sealed hours are outside the shift grid: {unknown}")
    return sorted(set(hours))


# ---------------------------------------------------------------------------
# Schema and persistence helpers
# ---------------------------------------------------------------------------

def configure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS patrol_shifts (
        id TEXT PRIMARY KEY,
        wall TEXT NOT NULL,
        wall_label TEXT,
        hours TEXT NOT NULL,
        start_hour INTEGER NOT NULL,
        end_hour INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'recording',
        rechecked_at TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS patrol_slots (
        shift_id TEXT NOT NULL REFERENCES patrol_shifts(id),
        hour INTEGER NOT NULL,
        position INTEGER NOT NULL,
        wall TEXT NOT NULL,
        conclusion_code TEXT NOT NULL CHECK(conclusion_code IN ('available','pending')),
        conclusion TEXT NOT NULL,
        note TEXT,
        revisions INTEGER NOT NULL DEFAULT 1,
        recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(shift_id, hour)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS patrol_seals (
        shift_id TEXT NOT NULL REFERENCES patrol_shifts(id),
        hour INTEGER NOT NULL,
        actor TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(shift_id, hour)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS patrol_slips (
        id TEXT PRIMARY KEY,
        shift_id TEXT NOT NULL REFERENCES patrol_shifts(id),
        sequence INTEGER NOT NULL,
        party TEXT NOT NULL CHECK(party IN ('works','finance')),
        bound_kind TEXT NOT NULL CHECK(bound_kind IN ('at_least','at_most')),
        start_hour INTEGER NOT NULL,
        end_hour INTEGER NOT NULL,
        hours TEXT NOT NULL,
        bound INTEGER NOT NULL,
        true_count INTEGER NOT NULL,
        ambiguity_ok INTEGER NOT NULL,
        actor TEXT,
        note TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(shift_id, sequence)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS patrol_settlements (
        shift_id TEXT PRIMARY KEY REFERENCES patrol_shifts(id),
        works_interval TEXT,
        finance_interval TEXT,
        wage_slots INTEGER NOT NULL,
        subsidy_slots INTEGER NOT NULL,
        pareto_optimal INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_patrol_slots_wall ON patrol_slots(wall)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_patrol_slots_shift_hour ON patrol_slots(shift_id, hour)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_patrol_slips_shift ON patrol_slips(shift_id, sequence)")


def _wall(data):
    wall = _field(data, WALL_FIELDS, default="west-window")
    if wall is None:
        wall = "west-window"
    if isinstance(wall, dict):
        wall = _field(wall, ("id", "name", "wall"))
    wall = _clean_text(str(wall), 64)
    return wall


def _shift_id(data, wall, hours, required=False):
    sid = _field(data, SHIFT_ID_FIELDS)
    if sid is None:
        if required:
            raise ValueError("Missing shift_id")
        return f"{wall}-{hours[0]}-{hours[-1]}"
    return _identifier(sid, "shift_id")


def _load_shift_row(db, sid):
    row = db.execute("SELECT * FROM patrol_shifts WHERE id=?", (sid,)).fetchone()
    if row is None:
        raise PatrolError(404, "patrol_shift_unknown", f"Patrol shift {sid} is unavailable")
    return dict(row)


def _ensure_shift(db, data, hours):
    wall = _wall(data)
    sid = _shift_id(data, wall, hours)
    row = db.execute("SELECT * FROM patrol_shifts WHERE id=?", (sid,)).fetchone()
    if row is None:
        db.execute(
            "INSERT INTO patrol_shifts(id,wall,wall_label,hours,start_hour,end_hour,status) "
            "VALUES(?,?,?,?,?,?, 'recording')",
            (sid, wall, _field(data, ("wall_name", "wallLabel", "墙名")),
             json.dumps(hours), hours[0], hours[-1]),
        )
        row = db.execute("SELECT * FROM patrol_shifts WHERE id=?", (sid,)).fetchone()
    else:
        stored = json.loads(row["hours"])
        merged = sorted(set(stored) | set(hours))
        if merged != stored:
            db.execute(
                "UPDATE patrol_shifts SET hours=?, start_hour=?, end_hour=?, "
                "updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (json.dumps(merged), merged[0], merged[-1], sid),
            )
            row = db.execute("SELECT * FROM patrol_shifts WHERE id=?", (sid,)).fetchone()
    return dict(row)


def _slot_rows(db, sid):
    return {r["hour"]: dict(r) for r in db.execute(
        "SELECT * FROM patrol_slots WHERE shift_id=? ORDER BY hour", (sid,))}


def _sealed_hours(db, sid):
    return {r["hour"] for r in db.execute(
        "SELECT hour FROM patrol_seals WHERE shift_id=?", (sid,))}


def _slip_rows(db, sid):
    return [dict(r) for r in db.execute(
        "SELECT * FROM patrol_slips WHERE shift_id=? ORDER BY sequence, rowid", (sid,))]


def _require_complete_records(shift, slots):
    missing = [h for h in json.loads(shift["hours"]) if h not in slots]
    if missing:
        raise PatrolError(409, "patrol_records_incomplete",
                          f"Shift is missing inspections for hours {missing}")


def _slot_view(row, sealed, reveal=True):
    code = row["conclusion_code"]
    hidden = bool(sealed) and not reveal
    echo = row["conclusion"]
    zh = ZH_AVAILABLE if code == AVAILABLE else ZH_PENDING
    if hidden:
        conclusion = state = status = result = verdict = "sealed"
        is_available = is_pending = None
    else:
        conclusion = state = status = result = verdict = echo
        is_available = code == AVAILABLE
        is_pending = code == PENDING
    hour = row["hour"]
    view = {
        "hour": hour,
        "slot": hour,
        "slot_hour": hour,
        "time": hour,
        "at": hour,
        "position": row["position"],
        "cell_index": row["position"],
        "index": row["position"],
        "conclusion": conclusion,
        "conclusion_code": code,
        "conclusion_en": CANONICAL_ECHO[code]["en"],
        "conclusion_zh": zh,
        "state": state,
        "status": status,
        "result": result,
        "verdict": verdict,
        "available": is_available,
        "pending": is_pending,
        "is_available": is_available,
        "is_pending": is_pending,
        "sealed": bool(sealed),
        "hidden": hidden,
        "note": row.get("note"),
        "revisions": row["revisions"],
        "recorded_at": row["recorded_at"],
    }
    if hidden:
        # Never carry the ground-truth label on a redacted cell.
        view.pop("conclusion_code", None)
        view.pop("conclusion_en", None)
        view.pop("conclusion_zh", None)
    return view


def _shift_summary(db, shift, reveal=True, include_slots=True):
    hours = json.loads(shift["hours"])
    slots = _slot_rows(db, shift["id"])
    sealed = _sealed_hours(db, shift["id"])
    rechecked = shift["status"] == "rechecked" or shift.get("rechecked_at") is not None
    slot_views = [_slot_view(slots[h], h in sealed, reveal=reveal)
                  for h in hours if h in slots]
    known_pending = sum(1 for h in hours if h in slots and slots[h]["conclusion_code"] == PENDING)
    known_available = sum(1 for h in hours if h in slots and slots[h]["conclusion_code"] == AVAILABLE)
    visible_pending = sum(1 for v in slot_views if v.get("pending") is True)
    visible_available = sum(1 for v in slot_views if v.get("available") is True)
    view = {
        "shift_id": shift["id"],
        "shift": shift["id"],
        "id": shift["id"],
        "wall": shift["wall"],
        "wall_id": shift["wall"],
        "wall_name": shift.get("wall_label") or shift["wall"],
        "hours": hours,
        "start_hour": shift["start_hour"],
        "end_hour": shift["end_hour"],
        "status": shift["status"],
        "rechecked": bool(rechecked),
        "sealed_hours": sorted(sealed),
        "sealed_count": len(sealed),
        "slot_count": len(slot_views),
        "count": len(slot_views),
        "total": len(hours),
        "pending_count": known_pending,
        "available_count": known_available,
        "pending": known_pending,
        "available": known_available,
        "待复核格数": known_pending,
        "可用格数": known_available,
        "封存整点": sorted(sealed),
    }
    if include_slots:
        view["slots"] = slot_views
        view["records"] = slot_views
        view["history"] = slot_views
        view["entries"] = slot_views
        view["items"] = slot_views
        view["cells"] = slot_views
        view["checks"] = slot_views
    if not reveal and sealed:
        # Party view only sees aggregate counts over revealed cells.
        view["visible_pending_count"] = visible_pending
        view["visible_available_count"] = visible_available
        view["pending_count"] = visible_pending
        view["available_count"] = visible_available
        view["待复核格数"] = visible_pending
        view["可用格数"] = visible_available
    return view


# ---------------------------------------------------------------------------
# Candidate-record reasoning
# ---------------------------------------------------------------------------

def _constraints_from_slips(slips, exclude=None):
    exclude = exclude or set()
    constraints = []
    for slip in slips:
        if slip["id"] in exclude:
            continue
        constraints.append((json.loads(slip["hours"]), slip["bound_kind"], slip["bound"]))
    return constraints


def _candidate_records(hours, sealed, truth):
    sealed_set = set(sealed)
    free = [h for h in hours if h in sealed_set]
    fixed = {h: truth[h] for h in hours if h not in sealed_set}
    for bits in itertools.product((0, 1), repeat=len(free)):
        record = dict(fixed)
        record.update(dict(zip(free, bits)))
        yield record


def _satisfies(record, constraints):
    for hours, kind, bound in constraints:
        count = sum(record[h] for h in hours)
        if kind == LOWER:
            if count < bound:
                return False
        elif count > bound:
            return False
    return True


def ambiguity_report(hours, sealed, truth, constraints):
    """For every sealed hour, both conclusions must remain feasible."""
    sealed = [h for h in hours if h in set(sealed)]
    reachable = {h: set() for h in sealed}
    feasible_count = 0
    for record in _candidate_records(hours, sealed, truth):
        if _satisfies(record, constraints):
            feasible_count += 1
            for h in sealed:
                reachable[h].add(record[h])
    report = {}
    preserved = True
    for h in sealed:
        can_available = 0 in reachable[h]
        can_pending = 1 in reachable[h]
        if not (can_available and can_pending):
            preserved = False
        report[h] = {"available": can_available, "pending": can_pending,
                     "plausible": can_available and can_pending}
    return {"preserved": preserved, "feasible_records": feasible_count, "cells": report}


def _ambiguity_preserved(hours, sealed, truth, constraints):
    return ambiguity_report(hours, sealed, truth, constraints)["preserved"]


def choose_bound(hours, sealed, truth, constraints, interval_hours, direction):
    """Tightest truthful bound that keeps every sealed cell ambiguous."""
    true_count = sum(truth[h] for h in interval_hours)
    if direction == LOWER:
        for bound in range(true_count, -1, -1):
            trial = constraints + [(list(interval_hours), LOWER, bound)]
            if _ambiguity_preserved(hours, sealed, truth, trial):
                return bound
        return 0
    for bound in range(true_count, len(interval_hours) + 1):
        trial = constraints + [(list(interval_hours), UPPER, bound)]
        if _ambiguity_preserved(hours, sealed, truth, trial):
            return bound
    return len(interval_hours)


def _settlement_view(db, shift, slips=None):
    if slips is None:
        slips = _slip_rows(db, shift["id"])
    works = next((s for s in slips if s["party"] == WORKS), None)
    finance = next((s for s in slips if s["party"] == FINANCE), None)
    row = db.execute("SELECT * FROM patrol_settlements WHERE shift_id=?",
                     (shift["id"],)).fetchone()
    persisted = dict(row) if row else None
    wage = works["bound"] if works else (persisted["wage_slots"] if persisted else None)
    subsidy = finance["bound"] if finance else (persisted["subsidy_slots"] if persisted else None)
    return {
        "wage_slots": wage,
        "subsidy_slots": subsidy,
        "wages": wage,
        "recognized_wage_slots": wage,
        "labor_wage_slots": wage,
        "wage_count": wage,
        "subsidies": subsidy,
        "retained_subsidy_slots": subsidy,
        "subsidy_count": subsidy,
        "retention": subsidy,
        "works_slip_id": works["id"] if works else None,
        "finance_slip_id": finance["id"] if finance else None,
        "persisted": persisted is not None,
        "pareto_optimal": persisted["pareto_optimal"] == 1 if persisted else None,
    }


def _shift_revealed(shift):
    return shift["status"] == "rechecked" or shift.get("rechecked_at") is not None


def _slip_view(row, settlement=None, reveal=True):
    hours = json.loads(row["hours"])
    is_works = row["party"] == WORKS
    bound = row["bound"]
    view = {
        "slip_id": row["id"],
        "id": row["id"],
        "slip": row["id"],
        "ticket": row["id"],
        "receipt": row["id"],
        "shift_id": row["shift_id"],
        "shift": row["shift_id"],
        "sequence": row["sequence"],
        "party": row["party"],
        "role": row["party"],
        "audience": row["party"],
        "side": row["party"],
        "party_zh": "工务" if is_works else "财务",
        "bound_kind": row["bound_kind"],
        "kind": "lower" if is_works else "upper",
        "direction": "lower" if is_works else "upper",
        "limit": row["bound_kind"],
        "start_hour": row["start_hour"],
        "end_hour": row["end_hour"],
        "start": row["start_hour"],
        "end": row["end_hour"],
        "hours": hours,
        "interval": {
            "start": row["start_hour"],
            "end": row["end_hour"],
            "hours": hours,
            "inclusive": True,
            "count_slots": len(hours),
        },
        "bound": bound,
        "value": bound,
        "answer": bound,
        "count": bound,
        "bound_value": bound,
        "ambiguity_preserved": bool(row["ambiguity_ok"]),
        "actor": row.get("actor"),
        "note": row.get("note"),
        "created_at": row["created_at"],
        "replayed": False,
    }
    if reveal:
        view.update({
            "true_count": row["true_count"],
            "real_count": row["true_count"],
            "actual_count": row["true_count"],
            "truthful": bool(
                (bound <= row["true_count"]) if is_works else (bound >= row["true_count"])),
            "holds": bool(
                (bound <= row["true_count"]) if is_works else (bound >= row["true_count"])),
        })
    if is_works:
        view.update({
            "minimum": bound,
            "lower_bound": bound,
            "min_count": bound,
            "at_least": bound,
            "至少": bound,
            "wage_slots": bound,
            "wages": bound,
            "recognized": bound,
            "recognized_wage_slots": bound,
            "labor_slots": bound,
            "wage_count": bound,
        })
    else:
        view.update({
            "maximum": bound,
            "upper_bound": bound,
            "max_count": bound,
            "at_most": bound,
            "至多": bound,
            "subsidy_slots": bound,
            "subsidies": bound,
            "retained": bound,
            "retained_subsidy_slots": bound,
            "subsidy_count": bound,
            "retention": bound,
        })
    if settlement is not None:
        view["settlement"] = settlement
    return view


# ---------------------------------------------------------------------------
# Actions: shift and records
# ---------------------------------------------------------------------------

def open_shift(db, data):
    hours = parse_hours(data)
    if not hours:
        raise ValueError("Shift needs at least one integer hour")
    shift = _ensure_shift(db, data, hours)
    created = shift["created_at"] == shift["updated_at"]
    return _shift_summary(db, shift, reveal=True) | {"created": created, "opened": True}


def list_shifts(db, data):
    rows = db.execute("SELECT * FROM patrol_shifts ORDER BY created_at, id").fetchall()
    shifts = []
    for row in rows:
        shift = dict(row)
        summary = _shift_summary(db, shift, reveal=True)
        slips = _slip_rows(db, shift["id"])
        summary["slip_count"] = len(slips)
        shifts.append(summary)
    wall = _field(data, WALL_FIELDS)
    if wall is not None:
        wall = _clean_text(str(wall), 64)
        shifts = [s for s in shifts if s["wall"] == wall]
    return {"shifts": shifts, "items": shifts, "count": len(shifts)}


def _upsert_slot(db, shift, hour, code, echo, note=None, actor=None):
    position = json.loads(shift["hours"]).index(hour)
    existing = db.execute("SELECT * FROM patrol_slots WHERE shift_id=? AND hour=?",
                          (shift["id"], hour)).fetchone()
    if existing is None:
        db.execute(
            "INSERT INTO patrol_slots(shift_id,hour,position,wall,conclusion_code,conclusion,note) "
            "VALUES(?,?,?,?,?,?,?)",
            (shift["id"], hour, position, shift["wall"], code, echo, note),
        )
        row = db.execute("SELECT * FROM patrol_slots WHERE shift_id=? AND hour=?",
                         (shift["id"], hour)).fetchone()
        return dict(row), True, False
    changed = existing["conclusion_code"] != code or existing["conclusion"] != echo
    if changed:
        db.execute(
            "UPDATE patrol_slots SET position=?, conclusion_code=?, conclusion=?, note=COALESCE(?,note), "
            "revisions=revisions+1 WHERE shift_id=? AND hour=?",
            (position, code, echo, note, shift["id"], hour),
        )
    elif note is not None:
        db.execute("UPDATE patrol_slots SET note=? WHERE shift_id=? AND hour=?",
                   (note, shift["id"], hour))
    row = db.execute("SELECT * FROM patrol_slots WHERE shift_id=? AND hour=?",
                     (shift["id"], hour)).fetchone()
    return dict(row), False, changed


def record_slot(db, data):
    batch = _field(data, RECORD_LIST_FIELDS)
    if isinstance(batch, list) and batch and all(isinstance(item, dict) for item in batch):
        return record_slots(db, data)
    sid_hint = _field(data, SHIFT_ID_FIELDS)
    existing_grid = None
    if sid_hint is not None:
        existing = db.execute("SELECT hours FROM patrol_shifts WHERE id=?",
                              (_identifier(sid_hint, "shift_id"),)).fetchone()
        if existing:
            existing_grid = json.loads(existing["hours"])
    hour = _resolve_cell_hour(data, existing_grid)
    raw_conclusion = _field(data, CONCLUSION_FIELDS)
    if raw_conclusion is None:
        raise ValueError("Missing conclusion for the patrol cell")
    code, echo = normalize_conclusion(raw_conclusion)
    try:
        hours = parse_hours(data)
    except ValueError:
        hours = list(existing_grid or [])
    # The record's own hour must be part of the shift grid.
    if hour not in hours:
        hours = sorted(set(hours) | {hour})
    shift = _ensure_shift(db, data, hours)
    note = _field(data, ("note", "detail", "remark", "备注"))
    note = _clean_text(str(note), 500) if note is not None else None
    row, created, changed = _upsert_slot(db, shift, hour, code, echo, note)
    slots = _slot_rows(db, shift["id"])
    sealed = _sealed_hours(db, shift["id"])
    view = _slot_view(row, hour in sealed, reveal=True)
    pending = sum(1 for s in slots.values() if s["conclusion_code"] == PENDING)
    result = {
        "shift_id": shift["id"], "shift": shift["id"], "wall": shift["wall"],
        "hour": hour, "slot": view, "record": view, "entry": view,
        "created": created, "changed": changed,
        "replayed": not created and not changed,
        "duplicate": not created and not changed,
        "idempotent": not created and not changed,
        "slot_count": len(slots), "count": len(slots),
        "pending_count": pending, "available_count": len(slots) - pending,
        "pending": pending, "待复核格数": pending,
    }
    result.update(_shift_summary(db, shift, reveal=True, include_slots=False))
    result["slot"] = view
    return result


def record_slots(db, data):
    rows = _field(data, RECORD_LIST_FIELDS)
    if not isinstance(rows, list) or not rows:
        raise ValueError("records must be a non-empty list")
    try:
        base_hours = parse_hours(data)
    except ValueError:
        derived = []
        for item in rows:
            if isinstance(item, dict):
                try:
                    derived.append(_resolve_cell_hour(item))
                except ValueError:
                    pass
        base_hours = sorted(set(derived))
        if not base_hours:
            raise ValueError("Provide the shift hours or an hour on every record")
    shift = _ensure_shift(db, data, base_hours)
    accepted, rejected, views = 0, [], []
    for index, item in enumerate(rows, 1):
        try:
            if not isinstance(item, dict):
                raise ValueError("record must be an object")
            hour = _resolve_cell_hour(item, json.loads(shift["hours"]))
            raw_conclusion = _field(item, CONCLUSION_FIELDS)
            if raw_conclusion is None:
                raise ValueError("missing conclusion")
            code, echo = normalize_conclusion(raw_conclusion)
            grid = json.loads(shift["hours"])
            if hour not in grid:
                db.execute("UPDATE patrol_shifts SET hours=?, start_hour=?, end_hour=?, "
                          "updated_at=CURRENT_TIMESTAMP WHERE id=?",
                          (json.dumps(sorted(set(grid) | {hour})),
                           min(grid + [hour]), max(grid + [hour]), shift["id"]))
                shift = _load_shift_row(db, shift["id"])
            note = item.get("note") or item.get("detail")
            note = _clean_text(str(note), 500) if note else None
            row, _created, _changed = _upsert_slot(db, shift, hour, code, echo, note)
            sealed = _sealed_hours(db, shift["id"])
            views.append(_slot_view(row, hour in sealed, reveal=True))
            accepted += 1
        except (ValueError, PatrolError) as exc:
            rejected.append({"row": index, "reason": "invalid_record", "message": str(exc)})
    summary = _shift_summary(db, shift, reveal=True)
    return {
        "shift_id": shift["id"], "shift": shift["id"], "wall": shift["wall"],
        "accepted": accepted, "recorded": accepted, "inserted": accepted,
        "rejected": rejected, "records": views, "slots": views, "history": views,
        "slot_count": summary["slot_count"], "count": summary["count"],
        "pending_count": summary["pending_count"], "available_count": summary["available_count"],
        "pending": summary["pending"], "待复核格数": summary["待复核格数"],
        "sealed_hours": summary["sealed_hours"],
    }


def read_shift(db, data):
    raw_sid = _field(data, SHIFT_ID_FIELDS)
    if raw_sid is None:
        wall = _wall(data)
        row = db.execute("SELECT id FROM patrol_shifts WHERE wall=? ORDER BY rowid DESC LIMIT 1",
                         (wall,)).fetchone()
        if row is None:
            raise ValueError("Missing shift_id")
        sid = row["id"]
    else:
        sid = _identifier(raw_sid, "shift_id")
    shift = _load_shift_row(db, sid)
    summary = _shift_summary(db, shift, reveal=True)
    slips = _slip_rows(db, sid)
    summary["slip_count"] = len(slips)
    summary["slips"] = [_slip_view(s, _settlement_view(db, shift, slips)) for s in slips]
    summary["readings"] = summary["slots"]
    summary["p95_note"] = "indexed readback"
    return summary


# ---------------------------------------------------------------------------
# Sealing and independent re-check
# ---------------------------------------------------------------------------

def seal_slots(db, data):
    sid = _identifier(_field(data, SHIFT_ID_FIELDS), "shift_id")
    shift = _load_shift_row(db, sid)
    hours = parse_sealed_hours(data, json.loads(shift["hours"]))
    if not hours:
        raise ValueError("Seal at least one integer hour")
    slots = _slot_rows(db, sid)
    missing = [h for h in hours if h not in slots]
    if missing:
        raise PatrolError(409, "patrol_records_incomplete",
                          f"Cannot seal hours without inspections: {missing}")
    actor = _field(data, ("actor", "sealed_by", "operator", "巡检员"))
    actor = _clean_text(str(actor), 64) if actor is not None else None
    previously = _sealed_hours(db, sid)
    for hour in hours:
        db.execute("INSERT OR IGNORE INTO patrol_seals(shift_id,hour,actor) VALUES(?,?,?)",
                   (sid, hour, actor))
    db.execute("UPDATE patrol_shifts SET status='sealed', updated_at=CURRENT_TIMESTAMP WHERE id=?", (sid,))
    sealed = _sealed_hours(db, sid)
    changed = sorted(set(hours) - previously)
    sealed_views = [_slot_view(slots[h], True, reveal=True) for h in sorted(sealed) if h in slots]
    return {
        "shift_id": sid, "shift": sid, "sealed_hours": sorted(sealed),
        "sealed": sealed_views, "sealed_slots": sealed_views,
        "sealed_count": len(sealed), "requested_hours": hours,
        "changed_hours": changed, "changed": bool(changed),
        "status": "sealed", "sealed": sorted(sealed),
        "待封存整点": hours, "已封存整点": sorted(sealed),
    }


def complete_recheck(db, data):
    sid = _identifier(_field(data, SHIFT_ID_FIELDS), "shift_id")
    shift = _load_shift_row(db, sid)
    # Independent re-inspection may confirm or correct sealed conclusions.
    findings = _field(data, ("results", "findings", "recheck_results", "复验结果", "conclusions"))
    applied = []
    if isinstance(findings, dict):
        items = []
        for key, value in findings.items():
            try:
                items.append((_hour(key, "result_hour"), value))
            except ValueError:
                continue
    elif isinstance(findings, list):
        items = []
        for item in findings:
            if isinstance(item, dict):
                h = _hour(_field(item, HOUR_FIELDS + ("hour",)), "result_hour")
                value = _field(item, CONCLUSION_FIELDS)
                items.append((h, value))
            elif isinstance(item, (list, tuple)) and len(item) == 2:
                items.append((_hour(item[0], "result_hour"), item[1]))
    else:
        items = []
    slots = _slot_rows(db, sid)
    for hour, raw in items:
        if hour not in json.loads(shift["hours"]) or raw is None:
            continue
        code, echo = normalize_conclusion(raw)
        if hour in slots:
            row, _c, changed = _upsert_slot(db, shift, hour, code, echo)
        else:
            shift = _ensure_shift(db, data | {"hours": json.loads(shift["hours"]) + [hour]},
                                   json.loads(shift["hours"]) + [hour])
            row, _c, _changed = _upsert_slot(db, shift, hour, code, echo)
        applied.append({"hour": hour, "conclusion": echo, "conclusion_code": code,
                        "changed": changed if hour in slots else True})
    db.execute("UPDATE patrol_shifts SET status='rechecked', rechecked_at=CURRENT_TIMESTAMP, "
              "updated_at=CURRENT_TIMESTAMP WHERE id=?", (sid,))
    shift = _load_shift_row(db, sid)
    summary = _shift_summary(db, shift, reveal=True)
    summary["recheck_applied"] = applied
    summary["rechecked"] = True
    return summary | {"rechecked": True, "status": "rechecked", "complete": True}


# ---------------------------------------------------------------------------
# Handover slips
# ---------------------------------------------------------------------------

def _resolve_decision_intervals(data, shift, slips):
    """Find the two canonical reporting intervals (explicit or first slips)."""
    hours = json.loads(shift["hours"])
    works_interval = _field(data, ("works_interval", "labor_interval", "work_interval",
                                   "works_period", "labor_period", "用工时段", "works"))
    finance_interval = _field(data, ("finance_interval", "subsidy_interval", "fund_interval",
                                     "finance_period", "subsidy_period", "补贴时段", "finance"))

    def resolve(spec, fallback_slip):
        if spec is not None:
            if isinstance(spec, dict):
                try:
                    return parse_interval(spec, hours)
                except ValueError:
                    pass
            if isinstance(spec, (list, tuple)) and len(spec) == 2:
                return _interval_from_ends(_hour(spec[0]), _hour(spec[1]), hours)
            if isinstance(spec, str):
                return parse_interval({"interval": spec}, hours)
        if fallback_slip is not None:
            return fallback_slip["start_hour"], fallback_slip["end_hour"], json.loads(fallback_slip["hours"])
        return None

    first_works = next((s for s in slips if s["party"] == WORKS), None)
    first_finance = next((s for s in slips if s["party"] == FINANCE), None)
    iw = resolve(works_interval, first_works)
    iff = resolve(finance_interval, first_finance)
    return iw, iff


def issue_slip(db, data):
    sid = _identifier(_field(data, SHIFT_ID_FIELDS), "shift_id")
    shift = _load_shift_row(db, sid)
    hours = json.loads(shift["hours"])
    slots = _slot_rows(db, sid)
    _require_complete_records(shift, slots)
    sealed = _sealed_hours(db, sid)
    party, direction = normalize_party(data)
    start, end, interval_hours = parse_interval(data, hours)
    reveal = _shift_revealed(shift)

    # Client-supplied slip identifiers are natural idempotency keys: a retry
    # returns the already issued slip without minting another one.
    client_id = _field(data, SLIP_ID_FIELDS)
    if client_id is not None:
        slip_id = _identifier(client_id, "slip_id")
        existing = db.execute("SELECT * FROM patrol_slips WHERE id=?", (slip_id,)).fetchone()
        if existing is not None:
            ex = dict(existing)
            same_request = (
                ex["shift_id"] == sid and ex["party"] == party
                and ex["start_hour"] == start and ex["end_hour"] == end
                and set(json.loads(ex["hours"])) == set(interval_hours))
            if not same_request:
                raise PatrolError(409, "slip_conflict",
                                  "Slip identifier was used for another handover slip")
            settlement = _settlement_view(db, shift, _slip_rows(db, sid))
            return _slip_view(ex, settlement, reveal=reveal) | {
                "replayed": True, "duplicate": True}

    truth = {h: (1 if slots[h]["conclusion_code"] == PENDING else 0) for h in hours}
    slips = _slip_rows(db, sid)
    constraints = _constraints_from_slips(slips)
    bound = choose_bound(hours, sealed, truth, constraints, interval_hours, direction)
    report = ambiguity_report(hours, sealed, truth,
                              constraints + [(list(interval_hours), direction, bound)])
    if not report["preserved"]:  # defensive: choose_bound guarantees this
        raise PatrolError(409, "sealed_cell_leak", "The requested bound would reveal a sealed conclusion")

    sequence = db.execute("SELECT COALESCE(MAX(sequence),0)+1 FROM patrol_slips WHERE shift_id=?",
                          (sid,)).fetchone()[0]
    if client_id is not None:
        slip_id = _identifier(client_id, "slip_id")
    else:
        slip_id = f"slip-{sid}-{sequence:04d}"
        # Extremely unlikely id collision across reopenings; fall back to a suffix.
        while db.execute("SELECT 1 FROM patrol_slips WHERE id=?", (slip_id,)).fetchone():
            sequence += 1
            slip_id = f"slip-{sid}-{sequence:04d}"

    actor = _field(data, ("actor", "claimed_by", "recipient_actor", "申请人", "领条人"))
    actor = _clean_text(str(actor), 64) if actor is not None else None
    note = _field(data, ("note", "memo", "备注"))
    note = _clean_text(str(note), 280) if note is not None else None
    db.execute(
        "INSERT INTO patrol_slips(id,shift_id,sequence,party,bound_kind,start_hour,end_hour,"
        "hours,bound,true_count,ambiguity_ok,actor,note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (slip_id, sid, sequence, party, direction, start, end, json.dumps(interval_hours),
         bound, sum(truth[h] for h in interval_hours), 1 if report["preserved"] else 0, actor, note),
    )
    if shift["status"] == "recording":
        db.execute("UPDATE patrol_shifts SET status='handed', updated_at=CURRENT_TIMESTAMP WHERE id=?", (sid,))
    slips = _slip_rows(db, sid)
    settlement = _settlement_view(db, shift, slips)
    row = db.execute("SELECT * FROM patrol_slips WHERE id=?", (slip_id,)).fetchone()
    view = _slip_view(dict(row), settlement, reveal=reveal)
    view["plausible_records"] = report["feasible_records"]
    view["sealed_ambiguity"] = {str(h): v for h, v in report["cells"].items()}
    return view


def list_slips(db, data):
    sid = _identifier(_field(data, SHIFT_ID_FIELDS), "shift_id")
    shift = _load_shift_row(db, sid)
    slips = _slip_rows(db, sid)
    party_filter = _field(data, PARTY_FIELDS)
    if party_filter is not None:
        party, _ = normalize_party(data)
        slips = [s for s in slips if s["party"] == party]
    settlement = _settlement_view(db, shift, slips if party_filter is None else _slip_rows(db, sid))
    reveal = _shift_revealed(shift)
    views = [_slip_view(s, settlement, reveal=reveal) for s in slips]
    all_rows = _slip_rows(db, sid)
    all_slips = [_slip_view(s, _settlement_view(db, shift, all_rows), reveal=reveal)
                 for s in all_rows]
    return {
        "shift_id": sid, "shift": sid, "wall": shift["wall"],
        "slips": views, "items": views, "handover_slips": views, "tickets": views,
        "all_slips": all_slips,
        "count": len(views), "total_slips": len(all_slips),
        "works_count": sum(1 for s in all_slips if s["party"] == WORKS),
        "finance_count": sum(1 for s in all_slips if s["party"] == FINANCE),
        "settlement": settlement,
        "wage_slots": settlement["wage_slots"],
        "subsidy_slots": settlement["subsidy_slots"],
        "wages": settlement["wage_slots"],
        "wage": settlement["wage_slots"],
        "recognized": settlement["wage_slots"],
        "subsidies": settlement["subsidy_slots"],
        "subsidy": settlement["subsidy_slots"],
        "retained": settlement["subsidy_slots"],
    }


def get_slip(db, data):
    slip_id = _identifier(_field(data, SLIP_ID_FIELDS), "slip_id")
    row = db.execute("SELECT * FROM patrol_slips WHERE id=?", (slip_id,)).fetchone()
    if row is None:
        raise PatrolError(404, "handover_slip_unknown", "Handover slip is unavailable")
    shift = _load_shift_row(db, dict(row)["shift_id"])
    return _slip_view(dict(row), _settlement_view(db, shift), reveal=_shift_revealed(shift))


def handover_view(db, data):
    """Party-facing read: sealed conclusions stay redacted until re-check."""
    sid = _identifier(_field(data, SHIFT_ID_FIELDS), "shift_id")
    shift = _load_shift_row(db, sid)
    reveal = shift["status"] == "rechecked" or shift.get("rechecked_at") is not None
    summary = _shift_summary(db, shift, reveal=reveal)
    slips = _slip_rows(db, sid)
    settlement = _settlement_view(db, shift, slips)
    summary["slips"] = [_slip_view(s, settlement, reveal=reveal) for s in slips]
    summary["settlement"] = settlement
    summary["sealed_conclusions_revealed"] = reveal
    return summary


# ---------------------------------------------------------------------------
# Verification and settlement decision
# ---------------------------------------------------------------------------

def evaluate_handover(db, data, persist=False):
    sid = _identifier(_field(data, SHIFT_ID_FIELDS), "shift_id")
    shift = _load_shift_row(db, sid)
    hours = json.loads(shift["hours"])
    slots = _slot_rows(db, sid)
    _require_complete_records(shift, slots)
    sealed = _sealed_hours(db, sid)
    truth = {h: (1 if slots[h]["conclusion_code"] == PENDING else 0) for h in hours}
    slips = _slip_rows(db, sid)
    constraints = _constraints_from_slips(slips)
    ambiguity = ambiguity_report(hours, sealed, truth, constraints)

    checked = []
    all_truthful = True
    for slip in slips:
        ih = json.loads(slip["hours"])
        true_count = sum(truth[h] for h in ih)
        if slip["bound_kind"] == LOWER:
            holds = slip["bound"] <= true_count
            tight = slip["bound"] == choose_bound(
                hours, sealed, truth,
                _constraints_from_slips(slips, exclude={slip["id"]}), ih, LOWER)
        else:
            holds = slip["bound"] >= true_count
            tight = slip["bound"] == choose_bound(
                hours, sealed, truth,
                _constraints_from_slips(slips, exclude={slip["id"]}), ih, UPPER)
        all_truthful = all_truthful and holds
        item = _slip_view(slip)
        item.update({"true_count_now": true_count, "real_count": true_count,
                     "holds_now": holds, "truthful_now": holds, "tight_given_others": tight})
        checked.append(item)

    # Pareto check on the first (canonical reporting-period) slip per party.
    primary_works = next((s for s in slips if s["party"] == WORKS), None)
    primary_finance = next((s for s in slips if s["party"] == FINANCE), None)
    wage_optimal = True
    subsidy_optimal = True
    max_wage = primary_works["bound"] if primary_works else None
    min_subsidy = primary_finance["bound"] if primary_finance else None
    if primary_works is not None:
        iw = json.loads(primary_works["hours"])
        cap = sum(truth[h] for h in iw)
        base = _constraints_from_slips(slips, exclude={primary_works["id"]})
        for candidate in range(primary_works["bound"] + 1, cap + 1):
            if _ambiguity_preserved(hours, sealed, truth,
                                    base + [(iw, LOWER, candidate)]):
                wage_optimal = False
                max_wage = candidate
                break
    if primary_finance is not None:
        iff = json.loads(primary_finance["hours"])
        floor = sum(truth[h] for h in iff)
        base = _constraints_from_slips(slips, exclude={primary_finance["id"]})
        for candidate in range(floor, primary_finance["bound"]):
            if _ambiguity_preserved(hours, sealed, truth,
                                    base + [(iff, UPPER, candidate)]):
                subsidy_optimal = False
                min_subsidy = candidate
                break

    pareto = wage_optimal and subsidy_optimal
    settlement = _settlement_view(db, shift, slips)
    wage = settlement["wage_slots"]
    subsidy = settlement["subsidy_slots"]

    iw, iff = _resolve_decision_intervals(data, shift, slips)
    decision_intervals = {
        "works": ({"start": iw[0], "end": iw[1], "hours": iw[2]} if iw else None),
        "finance": ({"start": iff[0], "end": iff[1], "hours": iff[2]} if iff else None),
    }

    # When no primary slip exists yet (e.g. a direct settle call carrying the
    # two reporting intervals), compute the same tight ambiguity-safe decision.
    decision_constraints = constraints
    if wage is None and iw is not None:
        wage = choose_bound(hours, sealed, truth, decision_constraints, iw[2], LOWER)
    if subsidy is None and iff is not None:
        if wage is not None and iw is not None and settlement["wage_slots"] is None:
            decision_constraints = decision_constraints + [(list(iw[2]), LOWER, wage)]
        subsidy = choose_bound(hours, sealed, truth, decision_constraints, iff[2], UPPER)
    if wage is None:
        wage = settlement.get("wage_slots")
    if subsidy is None:
        subsidy = settlement.get("subsidy_slots")

    if persist and wage is not None and subsidy is not None:
        db.execute(
            "INSERT INTO patrol_settlements(shift_id,works_interval,finance_interval,"
            "wage_slots,subsidy_slots,pareto_optimal) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(shift_id) DO UPDATE SET works_interval=excluded.works_interval,"
            "finance_interval=excluded.finance_interval,wage_slots=excluded.wage_slots,"
            "subsidy_slots=excluded.subsidy_slots,pareto_optimal=excluded.pareto_optimal,"
            "updated_at=CURRENT_TIMESTAMP",
            (sid, json.dumps(decision_intervals["works"]), json.dumps(decision_intervals["finance"]),
             wage, subsidy, 1 if pareto else 0),
        )
        settlement = _settlement_view(db, shift, slips)
        if settlement["wage_slots"] is None:
            settlement["wage_slots"] = wage
            settlement["wages"] = wage
            settlement["recognized_wage_slots"] = wage
            settlement["wage_count"] = wage
        if settlement["subsidy_slots"] is None:
            settlement["subsidy_slots"] = subsidy
            settlement["subsidies"] = subsidy
            settlement["retained_subsidy_slots"] = subsidy
            settlement["subsidy_count"] = subsidy

    reveal = shift["status"] == "rechecked" or shift.get("rechecked_at") is not None
    shift_view = _shift_summary(db, shift, reveal=reveal)
    return {
        "shift_id": sid, "shift": sid, "wall": shift["wall"],
        "rechecked": reveal,
        "slips": checked, "handover_slips": checked,
        "count": len(checked),
        "checks": {
            "all_bounds_truthful": all_truthful,
            "all_slips_verified": all_truthful,
            "sealed_ambiguity_preserved": ambiguity["preserved"],
            "pareto_optimal": pareto,
            "wage_bound_optimal": wage_optimal,
            "subsidy_bound_optimal": subsidy_optimal,
            "complete_records": True,
        },
        "verified": all_truthful and ambiguity["preserved"],
        "all_bounds_truthful": all_truthful,
        "ambiguity_preserved": ambiguity["preserved"],
        "pareto_optimal": pareto,
        "wage_optimal": wage_optimal,
        "subsidy_optimal": subsidy_optimal,
        "max_achievable_wage_slots": max_wage,
        "min_achievable_subsidy_slots": min_subsidy,
        "ambiguity": {str(h): v for h, v in ambiguity["cells"].items()},
        "feasible_records": ambiguity["feasible_records"],
        "settlement": settlement,
        "wage_slots": wage,
        "subsidy_slots": subsidy,
        "wages": wage,
        "wage": wage,
        "recognized": wage,
        "wage_recognized": wage,
        "recognized_wage_slots": wage,
        "work_slots": wage,
        "labor_slots": wage,
        "subsidies": subsidy,
        "subsidy": subsidy,
        "retained": subsidy,
        "subsidy_retained": subsidy,
        "retained_subsidy_slots": subsidy,
        "allowance_slots": subsidy,
        "grant_slots": subsidy,
        "decision_intervals": decision_intervals,
        "sealed_hours": sorted(sealed),
        "shift": shift_view,
        "records": shift_view["records"],
        "history": shift_view["history"],
        "待复核格数": shift_view["待复核格数"],
        "可用格数": shift_view["可用格数"],
    }


def verify_handover(db, data):
    return evaluate_handover(db, data, persist=False)


def settle_handover(db, data):
    result = evaluate_handover(db, data, persist=True)
    result["settled"] = True
    result["status"] = "settled"
    return result


def orchestrate(db, data):
    """One-call handover: record the grid, seal, then issue both slips."""
    hours = parse_hours(data)
    shift = _ensure_shift(db, data, hours)
    records = _field(data, RECORD_LIST_FIELDS)
    if isinstance(records, list) and records:
        record_slots(db, data)
    else:
        conclusions = _field(data, ("conclusions", "findings", "results"))
        if isinstance(conclusions, dict):
            batch = [{"hour": h, "conclusion": c} for h, c in conclusions.items()]
            record_slots(db, data | {"records": batch})
    sealed_hours = parse_sealed_hours(data, json.loads(_load_shift_row(db, shift["id"])["hours"]))
    if sealed_hours:
        seal_slots(db, data | {"sealed_hours": sealed_hours})

    works_spec = _field(data, ("works", "works_interval", "labor_interval", "用工时段"))
    finance_spec = _field(data, ("finance", "finance_interval", "subsidy_interval", "补贴时段"))
    works_payload = {"shift_id": shift["id"], "party": WORKS}
    finance_payload = {"shift_id": shift["id"], "party": FINANCE}
    if isinstance(works_spec, dict):
        works_payload.update(works_spec)
    elif isinstance(works_spec, (list, tuple)):
        works_payload.update({"start": works_spec[0], "end": works_spec[1]})
    elif works_spec is not None:
        works_payload.update({"interval": works_spec})
    else:
        works_payload.update({"start": _field(data, ("works_start", "works_start_hour"), default=hours[1] if len(hours) > 1 else hours[0]),
                              "end": _field(data, ("works_end", "works_end_hour"), default=hours[-1])})
    if isinstance(finance_spec, dict):
        finance_payload.update(finance_spec)
    elif isinstance(finance_spec, (list, tuple)):
        finance_payload.update({"start": finance_spec[0], "end": finance_spec[1]})
    elif finance_spec is not None:
        finance_payload.update({"interval": finance_spec})
    else:
        finance_payload.update({"start": _field(data, ("finance_start", "finance_start_hour"), default=hours[0]),
                                "end": _field(data, ("finance_end", "finance_end_hour"), default=hours[len(hours) - 2] if len(hours) > 1 else hours[-1])})
    works_slip = issue_slip(db, works_payload)
    finance_slip = issue_slip(db, finance_payload)
    report = evaluate_handover(db, {"shift_id": shift["id"]}, persist=True)
    return {
        "shift_id": shift["id"],
        "shift": report["shift"],
        "works_slip": works_slip,
        "finance_slip": finance_slip,
        "slips": report["slips"],
        "settlement": report["settlement"],
        "wage_slots": report["wage_slots"],
        "subsidy_slots": report["subsidy_slots"],
        "checks": report["checks"],
        "verified": report["verified"],
        "ambiguity": report["ambiguity"],
    }


# ---------------------------------------------------------------------------
# Descriptive function aliases for direct domain-level callers
# ---------------------------------------------------------------------------

open_patrol_shift = open_shift
create_patrol_shift = open_shift
record_inspection = record_slot
record_patrol_inspection = record_slot
record_inspections = record_slots
record_patrol_records = record_slots
read_patrol_shift = read_shift
read_shift_history = read_shift
patrol_shift_history = read_shift
list_patrol_slots = read_shift
seal_patrol_slots = seal_slots
seal_patrol_hours = seal_slots
complete_patrol_recheck = complete_recheck
run_patrol_recheck = complete_recheck
issue_handover_slip = issue_slip
issue_patrol_slip = issue_slip
list_handover_slips = list_slips
list_patrol_slips_view = list_slips
get_handover_slip = get_slip
read_patrol_handover = handover_view
verify_patrol_handover = verify_handover
check_patrol_handover = verify_handover
settle_patrol_handover = settle_handover
handover_patrol_shift = orchestrate
