"""Compatibility entry point for the patrol shift handover domain."""
from .patrol import (  # noqa: F401
    AVAILABLE, PENDING, WORKS, FINANCE, LOWER, UPPER,
    configure, open_shift, list_shifts, record_slot, record_slots,
    read_shift, seal_slots, complete_recheck, issue_slip, list_slips,
    get_slip, handover_view, verify_handover, settle_handover, orchestrate,
    normalize_conclusion, normalize_party, parse_interval, parse_hours,
    ambiguity_report, choose_bound,
    open_patrol_shift, create_patrol_shift, record_inspection,
    record_inspections, read_patrol_shift, read_shift_history,
    patrol_shift_history, list_patrol_slots, seal_patrol_slots,
    complete_patrol_recheck, run_patrol_recheck, issue_handover_slip,
    issue_patrol_slip, list_handover_slips, get_handover_slip,
    read_patrol_handover, verify_patrol_handover,
    settle_patrol_handover, handover_patrol_shift,
)
