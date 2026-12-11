"""Compatibility entry point for hourly inspection (patrol) records."""
from .patrol import (  # noqa: F401
    configure, open_shift, list_shifts, record_slot, record_slots,
    read_shift, seal_slots, complete_recheck, issue_slip, list_slips,
    get_slip, handover_view, verify_handover, settle_handover, orchestrate,
    record_inspection, record_inspections, read_patrol_shift,
    read_shift_history, seal_patrol_slots, complete_patrol_recheck,
    issue_handover_slip, list_handover_slips, verify_patrol_handover,
    settle_patrol_handover, handover_patrol_shift,
)
