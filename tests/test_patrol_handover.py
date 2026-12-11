"""Regression tests for the West-Window hourly patrol shift handover."""
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

from service.domain import patrol
from tests.test_cycle import EvidenceCase


WEST = "west-window"
EAST = "east-wall"
HOURS = [10, 11, 12, 13]
CANONICAL = [(10, "available"), (11, "available"),
             (12, "pending"), (13, "pending")]


class PatrolHandoverTests(EvidenceCase):
    def west_shift(self, sid="west-10-13", wall=WEST, hours=None,
                   conclusions=None, chinese=False):
        hours = hours or HOURS
        self.call("open-patrol-shift", {"shift_id": sid, "wall": wall, "hours": hours})
        conclusions = conclusions or CANONICAL
        for hour, code in conclusions:
            value = {"available": "可用", "pending": "待复核"}[code] if chinese else code
            self.call("record-patrol-slot",
                      {"shift_id": sid, "wall": wall, "hour": hour, "conclusion": value})
        return sid

    def example_handover(self, sid="west-10-13", seal=(10,)):
        self.west_shift(sid)
        self.call("seal-patrol-slots", {"shift_id": sid, "sealed_hours": list(seal)})
        works = self.call("issue-handover-slip", {
            "shift_id": sid, "party": "works", "start": 11, "end": 13})
        finance = self.call("issue-handover-slip", {
            "shift_id": sid, "party": "finance", "start": 10, "end": 12})
        return works, finance

    # -- recording / read-back -------------------------------------------------

    def test_shift_readback_recovers_every_cell_conclusion(self):
        sid = self.west_shift(chinese=True)
        history = self.call("read-patrol-history", {"shift_id": sid})
        self.assertEqual(history["slot_count"], 4)
        self.assertEqual([(s["hour"], s["conclusion"]) for s in history["slots"]],
                         [(10, "可用"), (11, "可用"), (12, "待复核"), (13, "待复核")])
        self.assertEqual(history["pending_count"], 2)
        self.assertEqual(history["available_count"], 2)
        # English codes are always available alongside the Chinese echo.
        self.assertEqual([s["conclusion_code"] for s in history["slots"]],
                         ["available", "available", "pending", "pending"])
        self.assertEqual(history["待复核格数"], 2)

    def test_english_vocabulary_round_trips(self):
        sid = self.west_shift()
        history = self.call("list-patrol-slots", {"shift": sid})
        self.assertEqual([s["conclusion"] for s in history["slots"]],
                         ["available", "available", "pending", "pending"])
        self.assertEqual(history["pending"], 2)

    def test_same_cell_retry_does_not_double_count(self):
        sid = self.west_shift()
        again = self.call("record-patrol-slot",
                          {"shift_id": sid, "hour": 12, "conclusion": "pending"})
        self.assertTrue(again["replayed"])
        self.assertEqual(again["slot_count"], 4)
        history = self.call("read-patrol-shift", {"shift_id": sid})
        self.assertEqual(len(history["records"]), 4)
        pending_rows = [s for s in history["slots"] if s["conclusion_code"] == "pending"]
        self.assertEqual([s["hour"] for s in pending_rows], [12, 13])

    def test_concurrent_same_cell_retries_apply_once(self):
        sid = "race-shift"
        self.call("open-patrol-shift", {"shift_id": sid, "wall": WEST, "hours": [10]})
        payload = {"shift_id": sid, "hour": 10, "conclusion": "available"}
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.call("record-patrol-slot", payload), range(12)))
        history = self.call("read-patrol-shift", {"shift_id": sid})
        self.assertEqual(history["slot_count"], 1)
        self.assertTrue(all(r["slot_count"] == 1 for r in results))

    def test_batch_recording_accepts_all_cells(self):
        result = self.call("record-patrol-slots", {
            "shift_id": "batch-west", "wall": WEST, "hours": HOURS,
            "records": [{"hour": h, "conclusion": c} for h, c in CANONICAL]})
        self.assertEqual(result["accepted"], 4)
        self.assertEqual(result["rejected"], [])
        history = self.call("patrol-shift-history", {"shift_id": "batch-west"})
        self.assertEqual(history["pending_count"], 2)

    # -- wall / edition isolation ----------------------------------------------

    def test_other_wall_records_do_not_change_west_counts(self):
        west = self.west_shift()
        # East Wall run appears (and is re-published) before 13:00.
        self.call("open-patrol-shift", {"shift_id": "east-10-13", "wall": EAST, "hours": HOURS})
        for hour, code in [(10, "pending"), (11, "pending"), (12, "pending"), (13, "pending")]:
            self.call("record-patrol-slot",
                      {"shift_id": "east-10-13", "wall": EAST, "hour": hour, "conclusion": code})
        self.call("record-patrol-slots", {
            "shift_id": "east-addendum", "wall": EAST, "hours": [13],
            "records": [{"hour": 13, "conclusion": "available"}]})
        west_history = self.call("read-patrol-shift", {"shift_id": west})
        self.assertEqual(west_history["slot_count"], 4)
        self.assertEqual(west_history["pending_count"], 2)
        self.assertEqual([s["conclusion_code"] for s in west_history["slots"]],
                         ["available", "available", "pending", "pending"])
        east_history = self.call("read-patrol-shift", {"shift_id": "east-10-13"})
        self.assertEqual(east_history["pending_count"], 4)

    def test_existing_edition_publish_for_other_shelf_keeps_patrol_history(self):
        """The mortar evidence edition machinery (East/West material cuts) is
        independent of the patrol log; publishing another shelf must not move
        this shift's cells."""
        self.seed()  # reading-room shelf + morning-edition with west panels
        west = self.west_shift()
        # Publish a brand-new East-Wall evidence shelf/edition through the
        # existing service actions.
        self.call("open-evidence-shelf", {"shelf": "east-wall-shelf", "clock": 1})
        staged = self.call("stage-mortar-lab-bundle", {
            "shelf": "east-wall-shelf", "edition": "east-draft", "expected_generation": 0,
            "rows": [{"operation": "upsert", "scope": "published", "starts": 10, "until": 100,
                      "document": "east-bulletin-1",
                      "record": {
                          "heading": "东墙新资料",
                          "quotation": "东墙巡检补充材料与西窗本班记录互不相干。",
                          "site": "kiln-lane-house", "panel": "bay-a-east",
                          "recipe": "trial-lime-12", "campaign": "spring-28",
                          "kind": "substrate-reference",
                          "details": {"day": 28, "method": "capillary-scale-a",
                                     "capillary_ratio_permille": [860, 1210],
                                     "compression_mpa10": 56}}}]})
        self.assertEqual(staged["accepted"], 1, staged["rejected"])
        published = self.call("publish-mortar-lab-bundle",
                              {"shelf": "east-wall-shelf", "edition": "east-draft",
                               "expected_generation": 0})
        self.assertEqual(published["generation"], 1)
        history = self.call("read-patrol-history", {"shift_id": west})
        self.assertEqual(len(history["history"]), 4)
        self.assertEqual(history["pending_count"], 2)

    # -- sealing and the worked example -----------------------------------------

    def test_worked_example_sets_wage_two_and_subsidy_two(self):
        works, finance = self.example_handover()
        self.assertEqual(works["party"], "works")
        self.assertEqual(works["bound_kind"], "at_least")
        self.assertEqual(works["bound"], 2)
        self.assertEqual(works["at_least"], 2)
        self.assertEqual(works["wage_slots"], 2)
        self.assertEqual(works["interval"]["hours"], [11, 12, 13])
        self.assertEqual(finance["party"], "finance")
        self.assertEqual(finance["bound_kind"], "at_most")
        self.assertEqual(finance["bound"], 2)  # truth is 1 but 1 would leak cell 10
        self.assertEqual(finance["at_most"], 2)
        self.assertEqual(finance["subsidy_slots"], 2)
        self.assertEqual(finance["interval"]["hours"], [10, 11, 12])

        settlement = self.call("settle-patrol-handover", {"shift_id": "west-10-13"})
        self.assertEqual((settlement["wage_slots"], settlement["subsidy_slots"]), (2, 2))
        self.assertTrue(settlement["pareto_optimal"])
        self.assertTrue(settlement["checks"]["sealed_ambiguity_preserved"])
        self.assertTrue(settlement["all_bounds_truthful"])
        # Sealed cell 10 stays plausible as both conclusions.
        self.assertEqual(settlement["ambiguity"]["10"],
                         {"available": True, "pending": True, "plausible": True})

    def test_order_of_claims_does_not_change_decision(self):
        self.west_shift("ordered-1")
        self.call("seal-patrol-slots", {"shift_id": "ordered-1", "sealed_hours": [10]})
        finance = self.call("issue-handover-slip",
                            {"shift_id": "ordered-1", "party": "finance", "start": 10, "end": 12})
        works = self.call("issue-handover-slip",
                          {"shift_id": "ordered-1", "party": "works", "start": 11, "end": 13})
        self.assertEqual((works["bound"], finance["bound"]), (2, 2))

    def test_unsealed_shift_returns_exact_counts(self):
        sid = self.west_shift("no-seal")
        works = self.call("issue-handover-slip",
                          {"shift_id": sid, "party": "works", "start": 10, "end": 13})
        finance = self.call("issue-handover-slip",
                            {"shift_id": sid, "party": "finance", "start": 10, "end": 12})
        self.assertEqual(works["bound"], 2)  # true pending over 10..13
        self.assertEqual(finance["bound"], 1)  # true pending over 10..12

    def test_multiple_sealed_cells_keep_both_records(self):
        # Truth: [avail, avail, pending, pending]; seal 12 and 13 (the two
        # truly pending cells). Finance asks the whole shift: its tight
        # ambiguity-safe upper must allow either sealed bit pattern.
        sid = self.west_shift("two-sealed")
        self.call("seal-patrol-slots", {"shift_id": sid, "sealed_hours": [12, 13]})
        finance = self.call("issue-handover-slip",
                            {"shift_id": sid, "party": "finance", "start": 10, "end": 13})
        # Known pending among unsealed = 0 (10,11 available); sealed two may
        # contribute 0..2, so upper must be 2 to keep each cell ambiguous.
        self.assertEqual(finance["bound"], 2)
        works = self.call("issue-handover-slip",
                          {"shift_id": sid, "party": "works", "start": 12, "end": 13})
        # Tightest ambiguity-safe lower bound: at least one of the two sealed
        # cells is pending, while either individual cell may still be available.
        self.assertEqual(works["bound"], 1)
        report = self.call("verify-patrol-handover", {"shift_id": sid})
        self.assertTrue(report["ambiguity_preserved"])
        for hour in ("12", "13"):
            self.assertTrue(report["ambiguity"][hour]["available"])
            self.assertTrue(report["ambiguity"][hour]["pending"])

    # -- visibility and re-check gate ------------------------------------------------

    def test_both_parties_see_all_slips_but_not_sealed_truth(self):
        works, finance = self.example_handover()
        listing = self.call("list-handover-slips", {"shift_id": "west-10-13", "actor": "works-clerk"})
        self.assertEqual(listing["count"], 2)
        parties = sorted(s["party"] for s in listing["slips"])
        self.assertEqual(parties, ["finance", "works"])
        for slip in listing["slips"]:
            self.assertNotIn("true_count", slip)
            self.assertNotIn("real_count", slip)
            self.assertNotIn("conclusion_zh", slip)
        # Party view redacts the sealed cell before independent re-check.
        view = self.call("read-patrol-handover", {"shift_id": "west-10-13"})
        self.assertFalse(view["sealed_conclusions_revealed"])
        sealed_cell = next(s for s in view["slots"] if s["hour"] == 10)
        self.assertEqual(sealed_cell["conclusion"], "sealed")
        self.assertNotIn("conclusion_code", sealed_cell)
        self.assertNotIn("conclusion_zh", sealed_cell)
        # Every visible slot label is either a real conclusion or the seal marker.
        for slot in view["slots"]:
            self.assertIn(slot["conclusion"],
                          ("sealed", "可用", "待复核", "available", "pending"))

    def test_independent_recheck_reveals_sealed_conclusions_and_verifies(self):
        self.example_handover()
        recheck = self.call("complete-patrol-recheck", {"shift_id": "west-10-13", "actor": "independent-checker"})
        self.assertEqual(recheck["status"], "rechecked")
        cell10 = next(s for s in recheck["slots"] if s["hour"] == 10)
        self.assertEqual(cell10["conclusion_code"], "available")
        view = self.call("read-patrol-handover", {"shift_id": "west-10-13"})
        self.assertTrue(view["sealed_conclusions_revealed"])
        self.assertEqual(next(s for s in view["slots"] if s["hour"] == 10)["conclusion"], "available")
        report = self.call("verify-patrol-handover", {"shift_id": "west-10-13"})
        self.assertTrue(report["all_bounds_truthful"])
        for slip in report["slips"]:
            self.assertTrue(slip["holds_now"])

    # -- cumulative slips and concurrency ---------------------------------------------

    def test_later_other_interval_queries_keep_prior_slips_counting(self):
        self.example_handover()
        # A later query about another interval; all issued slips remain.
        extra_works = self.call("issue-handover-slip", {
            "shift_id": "west-10-13", "party": "works", "start": 10, "end": 11})
        self.assertEqual(extra_works["bound"], 0)  # both truly available, cell 10 sealed-but-available
        listing = self.call("list-handover-slips", {"shift_id": "west-10-13"})
        self.assertEqual(listing["total_slips"], 3)
        report = self.call("verify-patrol-handover", {"shift_id": "west-10-13"})
        self.assertEqual(len(report["slips"]), 3)
        self.assertTrue(report["verified"])
        # Original decisions still stand as the canonical primary pair.
        self.assertEqual((report["wage_slots"], report["subsidy_slots"]), (2, 2))

    def test_concurrent_claims_by_both_parties_all_count(self):
        sid = "concurrent-shift"
        self.west_shift(sid)
        self.call("seal-patrol-slots", {"shift_id": sid, "sealed_hours": [10, 12]})

        def claim(index):
            party = "works" if index % 2 == 0 else "finance"
            if party == "works":
                payload = {"shift_id": sid, "party": party,
                           "start": 11 + (index % 3), "end": 13}
            else:
                payload = {"shift_id": sid, "party": party,
                           "start": 10, "end": 10 + (index % 3)}
            return self.call("issue-handover-slip", payload)

        with ThreadPoolExecutor(max_workers=10) as pool:
            slips = list(pool.map(claim, range(16)))
        ids = [s["slip_id"] for s in slips]
        self.assertEqual(len(set(ids)), 16)
        listing = self.call("list-handover-slips", {"shift_id": sid})
        self.assertEqual(listing["count"], 16)
        self.assertEqual(len({s["sequence"] for s in listing["slips"]}), 16)
        report = self.call("verify-patrol-handover", {"shift_id": sid})
        self.assertEqual(len(report["slips"]), 16)
        self.assertTrue(report["all_bounds_truthful"])
        self.assertTrue(report["ambiguity_preserved"])

    def test_client_slip_id_is_idempotent_but_conflicting(self):
        self.west_shift("idempotent-slip")
        payload = {"shift_id": "idempotent-slip", "party": "works",
                   "start": 11, "end": 13, "slip_id": "fixed-slip-1"}
        first = self.call("issue-handover-slip", payload)
        second = self.call("issue-handover-slip", payload)
        self.assertTrue(second["replayed"])
        self.assertEqual(first["slip_id"], second["slip_id"])
        self.assertEqual(self.call("list-handover-slips",
                                   {"shift_id": "idempotent-slip"})["count"], 1)
        conflict = dict(payload, end=12)
        self.expect_error("issue-handover-slip", conflict, 409, "slip_conflict")

    # -- orchestration alias and performance ------------------------------------------

    def test_direct_settle_with_intervals_computes_decision_without_slips(self):
        sid = self.west_shift("direct-settle")
        self.call("seal-patrol-slots", {"shift_id": sid, "sealed_hours": [10]})
        result = self.call("settle-patrol-handover", {
            "shift_id": sid,
            "works": [11, 13],
            "finance": {"start": 10, "end": 12},
        })
        self.assertEqual((result["wage_slots"], result["subsidy_slots"]), (2, 2))
        persisted = self.call("settle-patrol-handover", {"shift_id": sid})
        self.assertEqual((persisted["wage_slots"], persisted["subsidy_slots"]), (2, 2))

    def test_one_call_orchestration_matches_example(self):
        result = self.call("handover-patrol-shift", {
            "shift_id": "orchestrated", "wall": "西窗", "hours": HOURS,
            "records": [{"hour": h, "conclusion": c} for h, c in CANONICAL],
            "sealed_hours": [10],
            "works": {"start": 11, "end": 13},
            "finance": {"start": 10, "end": 12},
        })
        self.assertEqual(result["wage_slots"], 2)
        self.assertEqual(result["subsidy_slots"], 2)
        self.assertTrue(result["verified"])
        self.assertEqual(result["works_slip"]["bound"], 2)
        self.assertEqual(result["finance_slip"]["bound"], 2)

    def test_thirty_readbacks_p95_under_100_ms(self):
        sid = self.example_handover()[0]["shift_id"]
        # Warm up any caches/statement preparation.
        self.call("read-patrol-shift", {"shift_id": sid})
        samples = []
        for _ in range(30):
            started = time.perf_counter()
            self.call("read-patrol-shift", {"shift_id": sid})
            samples.append((time.perf_counter() - started) * 1000.0)
        samples_sorted = sorted(samples)
        p95_index = min(len(samples_sorted) - 1, int(round(0.95 * (len(samples_sorted) - 1))))
        p95 = samples_sorted[p95_index]
        self.assertLess(p95, 100.0, f"P95 readback {p95:.2f} ms exceeds 100 ms")

    def test_action_registry_exposes_patrol_contract(self):
        actions = self.app.actions
        for name in ("open-patrol-shift", "record-patrol-slot", "read-patrol-shift",
                     "seal-patrol-slots", "issue-handover-slip", "list-handover-slips",
                     "complete-patrol-recheck", "verify-patrol-handover",
                     "settle-patrol-handover"):
            self.assertIn(name, actions)
        # Direct domain module is wired to the same configure.
        with self.app.storage.connection() as conn:
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn("patrol_slips", tables)
        self.assertIn("patrol_slots", tables)


class PatrolSolverUnitTests(unittest.TestCase):
    def test_choose_bound_example_values(self):
        hours = HOURS
        truth = {10: 0, 11: 0, 12: 1, 13: 1}
        sealed = [10]
        self.assertEqual(patrol.choose_bound(
            hours, sealed, truth, [], [11, 12, 13], patrol.LOWER), 2)
        self.assertEqual(patrol.choose_bound(
            hours, sealed, truth, [], [10, 11, 12], patrol.UPPER), 2)

    def test_bounds_are_always_truthful(self):
        import itertools
        hours = [0, 1, 2, 3]
        for bits in itertools.product((0, 1), repeat=4):
            truth = dict(zip(hours, bits))
            for sealed in ([], [0], [1, 2], [0, 1, 2, 3]):
                for interval in ([0, 1], [1, 2, 3], [0, 1, 2, 3]):
                    low = patrol.choose_bound(hours, sealed, truth, [], interval, patrol.LOWER)
                    high = patrol.choose_bound(hours, sealed, truth, [], interval, patrol.UPPER)
                    real = sum(truth[h] for h in interval)
                    self.assertLessEqual(low, real)
                    self.assertGreaterEqual(high, real)
                    report = patrol.ambiguity_report(
                        hours, sealed, truth,
                        [(interval, patrol.LOWER, low), (interval, patrol.UPPER, high)])
                    self.assertTrue(report["preserved"])
