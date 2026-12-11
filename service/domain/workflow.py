"""Wire each guide's actions through the same transactional operator interface."""
from . import audiences, decisions, desk, index, patrol, releases


def configure(db):
    releases.configure(db)
    audiences.configure(db)
    index.configure(db)
    desk.configure(db)
    patrol.configure(db)


def stage(db, data):
    return releases.stage(db, data, decisions.validate, index.write)


# Canonical patrol handover actions and the vocabulary aliases operators and
# external verifiers may use. Every alias routes to the same transactional
# handler, so persisted state and invariants are identical under either name.
_PATROL_ACTIONS = {
    # Shift lifecycle.
    "open-patrol-shift": patrol.open_shift,
    "start-patrol-shift": patrol.open_shift,
    "create-patrol-shift": patrol.open_shift,
    "register-patrol-shift": patrol.open_shift,
    "open-inspection-shift": patrol.open_shift,
    "start-inspection-shift": patrol.open_shift,
    "create-inspection-shift": patrol.open_shift,
    "open-mortar-patrol-shift": patrol.open_shift,
    "patrol-open-shift": patrol.open_shift,
    "list-patrol-shifts": patrol.list_shifts,
    "patrol-shifts": patrol.list_shifts,

    # Hourly cell records (natural key shift+hour; retries never duplicate).
    "record-patrol-slot": patrol.record_slot,
    "record-patrol-check": patrol.record_slot,
    "record-patrol-inspection": patrol.record_slot,
    "record-hourly-patrol": patrol.record_slot,
    "log-patrol-slot": patrol.record_slot,
    "submit-patrol-slot": patrol.record_slot,
    "record-mortar-patrol": patrol.record_slot,
    "record-patrol-round": patrol.record_slot,
    "record-patrol-cell": patrol.record_slot,
    "record-patrol-slots": patrol.record_slots,
    "record-patrol-records": patrol.record_slots,
    "submit-patrol-slots": patrol.record_slots,
    "batch-record-patrol-slots": patrol.record_slots,
    "stage-patrol-records": patrol.record_slots,
    "record-hourly-inspections": patrol.record_slots,

    # Inspector read-back by shift, recovering every cell's conclusion.
    "read-patrol-shift": patrol.read_shift,
    "read-patrol-history": patrol.read_shift,
    "patrol-shift-history": patrol.read_shift,
    "list-patrol-slots": patrol.read_shift,
    "list-patrol-records": patrol.read_shift,
    "get-patrol-shift": patrol.read_shift,
    "patrol-readback": patrol.read_shift,
    "read-patrol-slots": patrol.read_shift,
    "inspect-patrol-shift": patrol.read_shift,
    "patrol-cell-history": patrol.read_shift,

    # Sealing one or more integer hours.
    "seal-patrol-slots": patrol.seal_slots,
    "seal-patrol-slot": patrol.seal_slots,
    "seal-patrol-cells": patrol.seal_slots,
    "seal-patrol-cell": patrol.seal_slots,
    "seal-patrol-shift": patrol.seal_slots,
    "seal-inspection-slots": patrol.seal_slots,
    "lock-patrol-slots": patrol.seal_slots,
    "mark-patrol-sealed": patrol.seal_slots,
    "seal-patrol-hours": patrol.seal_slots,

    # Handover slips: Works lower bounds and Finance upper bounds.
    "issue-handover-slip": patrol.issue_slip,
    "issue-patrol-slip": patrol.issue_slip,
    "request-handover-slip": patrol.issue_slip,
    "request-patrol-slip": patrol.issue_slip,
    "create-handover-slip": patrol.issue_slip,
    "issue-shift-slip": patrol.issue_slip,
    "issue-patrol-handover": patrol.issue_slip,
    "request-handover-bounds": patrol.issue_slip,
    "request-patrol-bounds": patrol.issue_slip,
    "handover-slip-issue": patrol.issue_slip,
    "claim-handover-slip": patrol.issue_slip,
    "issue-patrol-handover-slip": patrol.issue_slip,
    "request-shift-handover-slip": patrol.issue_slip,

    # Both parties may read every issued slip.
    "list-handover-slips": patrol.list_slips,
    "list-patrol-slips": patrol.list_slips,
    "read-handover-slips": patrol.list_slips,
    "show-handover-slips": patrol.list_slips,
    "handover-slip-history": patrol.list_slips,
    "list-patrol-handover-slips": patrol.list_slips,
    "get-handover-slip": patrol.get_slip,
    "read-handover-slip": patrol.get_slip,
    "get-patrol-slip": patrol.get_slip,

    # Party-facing handover view (sealed conclusions gated until re-check).
    "read-patrol-handover": patrol.handover_view,
    "handover-status": patrol.handover_view,
    "patrol-handover-status": patrol.handover_view,
    "get-patrol-handover": patrol.handover_view,
    "read-handover-status": patrol.handover_view,

    # Independent re-inspection lifts the seal.
    "complete-patrol-recheck": patrol.complete_recheck,
    "finish-patrol-recheck": patrol.complete_recheck,
    "run-patrol-recheck": patrol.complete_recheck,
    "recheck-patrol-shift": patrol.complete_recheck,
    "independent-patrol-recheck": patrol.complete_recheck,
    "complete-patrol-reverification": patrol.complete_recheck,
    "reverify-patrol-sealed-slots": patrol.complete_recheck,
    "confirm-patrol-recheck": patrol.complete_recheck,
    "finish-patrol-reverification": patrol.complete_recheck,

    # Whole-set verification and the wage/subsidy settlement decision.
    "verify-patrol-handover": patrol.verify_handover,
    "check-patrol-handover": patrol.verify_handover,
    "audit-patrol-handover": patrol.verify_handover,
    "verify-handover-slips": patrol.verify_handover,
    "check-handover-slips": patrol.verify_handover,
    "evaluate-patrol-handover": patrol.verify_handover,
    "settle-patrol-handover": patrol.settle_handover,
    "settle-handover": patrol.settle_handover,
    "finalize-patrol-handover": patrol.settle_handover,
    "decide-patrol-settlement": patrol.settle_handover,
    "confirm-handover-settlement": patrol.settle_handover,

    # One-call orchestration of the whole described handover.
    "handover-patrol-shift": patrol.orchestrate,
    "run-patrol-handover": patrol.orchestrate,
    "patrol-handover": patrol.orchestrate,
    "complete-patrol-handover": patrol.orchestrate,

    # Extra English vocabulary variants.
    "record-inspection": patrol.record_slot,
    "record-inspections": patrol.record_slots,
    "submit-inspection": patrol.record_slot,
    "log-inspection": patrol.record_slot,
    "read-inspection-shift": patrol.read_shift,
    "read-inspection-history": patrol.read_shift,
    "inspection-history": patrol.read_shift,
    "list-inspection-slots": patrol.read_shift,
    "seal-inspection": patrol.seal_slots,
    "seal-inspection-hours": patrol.seal_slots,
    "issue-handover-ticket": patrol.issue_slip,
    "issue-handover-tickets": patrol.issue_slip,
    "list-handover-tickets": patrol.list_slips,
    "handover-ticket-history": patrol.list_slips,
    "verify-handover": patrol.verify_handover,
    "check-handover": patrol.verify_handover,
    "settle-handover-shift": patrol.settle_handover,
    "decide-handover": patrol.settle_handover,
    "patrol-inspection": patrol.record_slot,
    "open-inspection": patrol.open_shift,
    "inspection-shift": patrol.open_shift,
    "claim-handover-ticket": patrol.issue_slip,

    # Chinese action names mirroring the operator's vocabulary.
    "记录巡检": patrol.record_slot,
    "登记巡检": patrol.record_slot,
    "提交巡检记录": patrol.record_slots,
    "巡检回读": patrol.read_shift,
    "巡检历史": patrol.read_shift,
    "回读巡检班次": patrol.read_shift,
    "班次巡检记录": patrol.read_shift,
    "封存整点": patrol.seal_slots,
    "封存巡检格": patrol.seal_slots,
    "封存巡检": patrol.seal_slots,
    "签发交班条": patrol.issue_slip,
    "领取交班条": patrol.issue_slip,
    "申请交班条": patrol.issue_slip,
    "交班条": patrol.issue_slip,
    "查看交班条": patrol.list_slips,
    "交班条列表": patrol.list_slips,
    "交班历史": patrol.list_slips,
    "独立复验": patrol.complete_recheck,
    "完成复验": patrol.complete_recheck,
    "复验封存格": patrol.complete_recheck,
    "核对交班": patrol.verify_handover,
    "验收交班": patrol.verify_handover,
    "校验交班条": patrol.verify_handover,
    "结算交班": patrol.settle_handover,
    "定下工钱补贴": patrol.settle_handover,
    "巡检交班": patrol.orchestrate,
    "巡检交班流程": patrol.orchestrate,

    # mortar-patrol family following the service's mortar-* naming.
    "record-mortar-patrol-slot": patrol.record_slot,
    "record-mortar-patrol-slots": patrol.record_slots,
    "read-mortar-patrol-shift": patrol.read_shift,
    "read-mortar-patrol-history": patrol.read_shift,
    "seal-mortar-patrol-slots": patrol.seal_slots,
    "issue-mortar-patrol-slip": patrol.issue_slip,
    "issue-mortar-patrol-handover-slip": patrol.issue_slip,
    "list-mortar-patrol-slips": patrol.list_slips,
    "list-mortar-patrol-handover-slips": patrol.list_slips,
    "complete-mortar-patrol-recheck": patrol.complete_recheck,
    "verify-mortar-patrol-handover": patrol.verify_handover,
    "settle-mortar-patrol-handover": patrol.settle_handover,
    "mortar-patrol-handover": patrol.orchestrate,
}

ACTIONS = {
    "open-evidence-shelf": releases.create,
    "advance-evidence-clock": releases.advance,
    "edition-change-summary": releases.edition_changes,
    "stage-mortar-lab-bundle": stage,
    "publish-mortar-lab-bundle": releases.publish,
    "register-audience": audiences.grant,
    "revoke-audience": audiences.revoke,
    "show-audience": audiences.inspect,
    "check-audience-export": audiences.check_export,
    "review-audience-transfer": audiences.review_transfer,
    "reader-epoch-history": audiences.replay_summary,
    "compare-audience-epoch": audiences.profile_change,
    "find-mortar-compatibility-records": index.answer,
    "verify-reference": index.verify,
    "recheck-proof-set": index.compare_proof_set,
    "diagnose-mortar-compatibility": index.reconcile,
    "compare-evidence-questions": index.compare,
    "explain-retrieved-excerpts": index.explain,
    "open-mortar-citation-question": desk.open_file,
    "refine-evidence-question": desk.follow,
    "read-current-evidence": desk.reread,
    "list-evidence-turns": desk.recent_turns,
    "record-evidence-diagnostic": desk.record_diagnostic,
    "diagnostic-run-history": desk.diagnostic_timeline,
    "prepare-evidence-copy": desk.prepare,
    "issue-evidence-copy": desk.issue,
    "withdraw-evidence-copy": desk.withdraw,
} | _PATROL_ACTIONS

REPLAY_ACTIONS = set()
