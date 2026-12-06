"""Acceptance tests for the two-window named handover notary.

Run from repository root:
    python3 -m unittest tests.test_handover -v
or simply:
    python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from renovote.cli import main  # noqa: E402
from renovote.gitworktree import ensure_current_tally_worktree, run_python_checks  # noqa: E402
from renovote.handover import (  # noqa: E402
    HandoverBook,
    collect_attachments,
    issue_certificate,
    load_handover_case,
    run_current_term_pilot,
    run_handover_shift,
    seal_volume,
    verify_certificate,
)
from renovote.lineage import run_correction_matrix  # noqa: E402
from renovote.repository import DEFAULT_DATA_DIR  # noqa: E402


class HandoverShiftTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="renovote-handover-test-"))
        cls.case = load_handover_case(DEFAULT_DATA_DIR)
        # Shared context exercises the real baseline tally and late rev-2 branch.
        from renovote.handover import build_shift_context
        cls.context = build_shift_context(DEFAULT_DATA_DIR, cls.tmp / "source_evidence")
        cls.whole = run_handover_shift(
            DEFAULT_DATA_DIR, cls.tmp / "shift_whole", mode="whole",
            case=cls.case, context=cls.context, repo_root=ROOT,
        )
        cls.item = run_handover_shift(
            DEFAULT_DATA_DIR, cls.tmp / "shift_item", mode="item",
            case=cls.case, context=cls.context, repo_root=ROOT,
        )

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_bundled_round_and_continuation_checks_pass(self) -> None:
        # Filenames are deliberately semantic: vote.py is the full-round check;
        # rev.py is the revision/carried-vote check.
        full_round = run_python_checks(ROOT, "baseline_checks/vote.py")
        continuation = run_python_checks(ROOT, "baseline_checks/rev.py")
        self.assertTrue(full_round["ok"], full_round["stderr"])
        self.assertIn("P-LNW@rev-1 authorized", full_round["stdout"])
        self.assertTrue(continuation["ok"], continuation["stderr"])
        self.assertIn("V21 extends the new branch", continuation["stdout"])

    def test_whole_mode_delivers_correct_versions_to_correct_windows(self) -> None:
        self.assertTrue(self.whole["all_checks_passed"], self.whole["checks"])
        recipients = {r["agenda_id"]: r for r in self.whole["recipients"]}
        self.assertEqual("SCR-LIN-01", recipients["AG-01"]["successor_id"])
        self.assertEqual("林砚", recipients["AG-01"]["successor_name"])
        self.assertEqual("HW-W1", recipients["AG-01"]["window_id"])
        self.assertEqual("P-LNW@rev-1", recipients["AG-01"]["proposal"])
        self.assertEqual(["V01", "V02", "V03", "V04", "V05", "V06", "V07",
                          "V08", "V09", "V10", "V11"],
                         self.whole["correction_lineage"]["A"]["support_ballot_ids"])

        self.assertEqual("SCR-SHEN-02", recipients["AG-02"]["successor_id"])
        self.assertEqual("沈续", recipients["AG-02"]["successor_name"])
        self.assertEqual("HW-W2", recipients["AG-02"]["window_id"])
        self.assertEqual("P-LNW@rev-2", recipients["AG-02"]["proposal"])
        lineage_b = self.whole["correction_lineage"]["B"]
        self.assertEqual(["V08", "V09", "V10", "V11", "V21"], lineage_b["matched_ballot_ids"])
        self.assertEqual(["V08", "V09", "V10", "V11"], lineage_b["carried_ballot_ids"])
        self.assertEqual([f"V{i:02d}" for i in range(1, 8)],
                         lineage_b["not_transferable_direct"])
        oral_checks = [
            c for c in self.whole["checks"]
            if c["name"] == "same_title_or_oral_endorsement_cannot_borrow_prior_consent"
        ]
        self.assertTrue(oral_checks and oral_checks[0]["ok"], oral_checks)

    def test_absent_successor_cannot_receive_other_window_certificate(self) -> None:
        book = HandoverBook(self.whole["book_dir"])
        cert_a = book.certificates[0]
        wrong_window = next(w for w in self.case["windows"] if w["window_id"] == "HW-W2")
        with self.assertRaisesRegex(Exception, "not assigned to window"):
            issue_certificate(
                case=self.case, agenda=self.case["agenda"][0],
                decision=cert_a["decision"], successor=cert_a["named_successor"],
                window=wrong_window, attachments=[], issued_at="2026-12-06T14:00:00+08:00",
                certificate_id="HC-SHOULD-NOT-EXIST",
            )

    def test_whole_volume_seal_publishes_complete_handover(self) -> None:
        self.assertTrue(self.whole["council_notice"]["publishable"])
        self.assertEqual("ACCEPTED", self.whole["council_notice"]["decision"][:8])
        book = HandoverBook(self.whole["book_dir"])
        status = book.status_report()
        self.assertEqual(2, status["accepted_count"])
        self.assertEqual(1, status["pending_count"])
        self.assertEqual("AG-03", status["pending"][0]["agenda_id"])
        self.assertTrue(status["chain_ok"])
        verified = book.verify_book(self.case, repo_root=ROOT)
        self.assertTrue(verified["ok"], verified)

    def test_item_seals_deliver_separate_pages_but_cannot_publish_volume(self) -> None:
        self.assertTrue(self.item["all_checks_passed"], self.item["checks"])
        self.assertFalse(self.item["council_notice"]["publishable"])
        self.assertIn("WHOLE_VOLUME_SEAL_REQUIRED",
                      self.item["council_notice"]["decision"])
        self.assertIn("item seals cannot prove complete-volume", self.item["publication_error"])
        book = HandoverBook(self.item["book_dir"])
        verified = book.verify_book(self.case, repo_root=ROOT)
        self.assertTrue(verified["ok"], verified)
        endorsements = [
            e["endorsement_id"]
            for cert in book.certificates
            for e in cert["seal_endorsements"]
        ]
        self.assertEqual(2, len(endorsements))
        self.assertTrue(any("SEAL-ITEM-W1" in e for e in endorsements))
        self.assertTrue(any("SEAL-ITEM-W2" in e for e in endorsements))

    def test_cli_status_and_verify_reopen_book(self) -> None:
        self.assertEqual(0, main(["--data", str(DEFAULT_DATA_DIR), "handover-verify",
                                   "--book", self.whole["book_dir"]]))
        self.assertEqual(0, main(["handover-status", "--book", self.whole["book_dir"]]))

    def test_certificate_tamper_is_detected(self) -> None:
        book = HandoverBook(self.whole["book_dir"])
        cert = copy.deepcopy(book.certificates[0])
        original_key = self.case["keys"]["notary_hmac_key"]
        self.assertTrue(verify_certificate(cert, original_key, repo_root=ROOT)["ok"])

        tampered = copy.deepcopy(cert)
        tampered["decision"]["composition"][0]["approved_quota"] += 1
        result = verify_certificate(tampered, original_key, repo_root=ROOT)
        self.assertFalse(result["ok"])
        self.assertTrue(any("decision binding digest mismatch" in p or "hash mismatch" in p
                              for p in result["problems"]))

        bad_seal = copy.deepcopy(cert)
        bad_seal["notary_seal"]["code"] = "0" * 64
        self.assertFalse(verify_certificate(bad_seal, original_key)["ok"])

    def test_attachment_kind_allowlist_is_enforced(self) -> None:
        agenda = copy.deepcopy(self.case["agenda"][0])
        attachments = collect_attachments(agenda, ROOT)
        self.assertTrue(any(a["path"] == "data/ballots.json" for a in attachments))
        bad_agenda = copy.deepcopy(agenda)
        bad_agenda["attachments"] = [{"kind": "forbidden_oral_note", "path": "data/round.json"}]
        with self.assertRaises(Exception):
            collect_attachments(bad_agenda, ROOT)

    def test_seal_kind_and_window_scope_are_enforced(self) -> None:
        whole = next(s for s in self.case["seals"] if s["seal_id"] == "SEAL-WHOLE-HANDOVER")
        item_w1 = next(s for s in self.case["seals"] if s["seal_id"] == "SEAL-ITEM-W1")
        volume = {"volume_id": "V", "shift_id": self.case["shift"]["shift_id"], "volume_root": "r"}
        with self.assertRaisesRegex(Exception, "only in HW-W2"):
            seal_volume(volume, whole, window_id="HW-W1", issued_at="x",
                        seal_key=self.case["keys"][whole["key_ref"]])
        with self.assertRaisesRegex(Exception, "item seals cannot prove"):
            seal_volume(volume, item_w1, window_id="HW-W1", issued_at="x",
                        seal_key=self.case["keys"][item_w1["key_ref"]])


class PilotMutationTest(unittest.TestCase):
    def test_key_vote_and_registry_mutations_do_not_rewrite_original_cert_page(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="renovote-pilot-test-"))
        try:
            pilot = run_current_term_pilot(DEFAULT_DATA_DIR, tmp / "pilot")
            self.assertTrue(pilot["all_checks_passed"], pilot["checks"])
            mutation = pilot["source_mutation"]
            self.assertEqual("V11", mutation["withdrawn_ballot_id"])
            self.assertEqual(10, mutation["minus_count"])
            self.assertEqual([], mutation["minus_authorized_keys"])
            self.assertTrue(mutation["decision_digest_unchanged_after_restore"])
            changed = pilot["registry_mutation"]["changed_rows"]
            self.assertEqual(1, len(changed))
            self.assertEqual("SCR-LIN-01", changed[0]["successor_id"])
            self.assertEqual(
                pilot["page_and_file_hashes"]["page_hash"],
                pilot["page_and_file_hashes"]["page_file_sha256_after_all_mutations"],
            )
            self.assertEqual(
                pilot["page_and_file_hashes"]["certificates_json_sha256_before"],
                pilot["page_and_file_hashes"]["certificates_json_sha256_after"],
            )
            cert_path = Path(pilot["certificate_path"])
            cert = json.loads(cert_path.read_text(encoding="utf-8"))[0]
            self.assertEqual("ROSTER-V1", cert["named_successor"]["roster_version"])
            result = verify_certificate(
                cert, load_handover_case(DEFAULT_DATA_DIR)["keys"]["notary_hmac_key"], repo_root=ROOT
            )
            self.assertTrue(result["ok"], result["problems"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class CorrectionMatrixTest(unittest.TestCase):
    def test_revision_withdrawal_reissue_chains_bind_distinct_cohorts(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="renovote-lineage-test-"))
        try:
            report = run_correction_matrix(tmp / "matrix")
            self.assertTrue(report["all_checks_passed"], report["checks"])
            self.assertEqual(
                ["HC-LINEAGE-01-ORIGINAL", "HC-LINEAGE-02-REVISION",
                 "HC-LINEAGE-03-WITHDRAWAL", "HC-LINEAGE-04-REISSUE"],
                report["certificates"],
            )
            graph = report["correction_graph"]
            self.assertEqual(["HC-LINEAGE-01-ORIGINAL"], graph["HC-LINEAGE-02-REVISION"])
            self.assertEqual(["HC-LINEAGE-01-ORIGINAL"], graph["HC-LINEAGE-03-WITHDRAWAL"])
            self.assertIn("HC-LINEAGE-03-WITHDRAWAL", graph["HC-LINEAGE-04-REISSUE"])
            self.assertEqual(["N1", "N2", "N3", "N4"], report["ballot_cohorts"]["reissue"])
            book = HandoverBook(report["book_dir"])
            self.assertTrue(book.verify_chain()[0])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class GitWorktreeHelperTest(unittest.TestCase):
    def test_helper_creates_and_reuses_registered_worktree(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="renovote-git-wt-test-"))
        try:
            repo = tmp / "repo"
            repo.mkdir()
            import subprocess
            subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True,
                           capture_output=True, text=True)
            subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Handover Test"], cwd=repo, check=True)
            (repo / "tally.txt").write_text("current tally\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-m", "tally snapshot"], cwd=repo, check=True,
                           capture_output=True, text=True)

            first = ensure_current_tally_worktree(repo, target_rel="wt", branch="tally-branch")
            self.assertTrue((Path(first["worktree_path"]) / "tally.txt").is_file())
            self.assertEqual("tally-branch", first["branch"])
            second = ensure_current_tally_worktree(repo, target_rel="wt", branch="tally-branch")
            self.assertEqual(first["head"], second["head"])
            self.assertTrue(any(w["worktree"].endswith("/wt") for w in second["git_worktree_list"]))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
