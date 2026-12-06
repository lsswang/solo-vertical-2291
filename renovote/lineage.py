"""Same-number correction matrix: revision, withdrawal and reissue.

The main shift uses the real P-LNW rev-1 -> rev-2 chain.  This small,
deterministic matrix additionally exercises the three correction relations
called out in the handover question on one identical proposal number/title:

* ``revision``  -- a changed revision is certified on its own current votes;
* ``withdrawal`` -- losing a pivotal sealed-round consent makes the old
  decision ineffective, and the withdrawal certificate keeps the old binding;
* ``reissue`` -- a later reissue uses a fresh signed cohort and can trace back
  through the withdrawal without borrowing the old title-only consent.
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from .engine import evaluate_round
from .handover import (
    HandoverBook,
    issue_certificate,
    make_decision_binding,
    verify_certificate,
    ballot_ref,
)
from .repository import dump_json

MATRIX_KEY = "fictional-lineage-matrix-notary-key-2184"
PROPOSAL = "P-LINEAGE-SAME"
TITLE = "同名议案：巷口公共修缮（更正关系矩阵）"


def _round_cfg(round_id: str) -> dict[str, Any]:
    return {
        "round_id": round_id,
        "round_name": "更正关系矩阵轮次",
        "budget_cap": 5000,
        "majority_rule": "strict_more_than_half",
    }


def _package(revision: str, detail_id: str, quota: int) -> dict[str, Any]:
    return {
        "proposal_id": PROPOSAL,
        "revision": revision,
        "title": TITLE,
        "lines": [
            {
                "item_code": "WAL",
                "role": "wall_repair",
                "detail_id": detail_id,
                "detail_name": f"围墙修缮明细 {detail_id}",
                "amount_quota": quota,
                "unit": "米",
                "condition_tags": [],
            }
        ],
        "total_quota": quota,
    }


def _ballot(bid: str, *, revision: str = "rev-1", proposal_id: str = PROPOSAL,
            signed_at: str = "2026-12-01T09:00:00+08:00") -> dict[str, Any]:
    return {
        "ballot_id": bid,
        "group_id": f"G-{bid}",
        "group_name": f"更正矩阵签署组 {bid}",
        "signed_at": signed_at,
        "seal_round_id": "HM-LINEAGE",
        "kind": "direct_package",
        "endorsement": f"{bid}：仅对 {proposal_id}@{revision} 的公布整包表达同意",
        "consent": {"mode": "exact_package", "proposal_id": proposal_id, "revision": revision},
    }


def _case() -> dict[str, Any]:
    return {
        "schema": "renovote.lineage_matrix_case/v1",
        "shift": {"shift_id": "HANDOVER-LINEAGE-MATRIX", "term_id": "TERM-LINEAGE"},
        "keys": {"notary_hmac_key": MATRIX_KEY},
        "windows": [
            {"window_id": "LW-W1", "label": "原始轮窗口", "opens_at": "2026-12-01T09:00:00+08:00",
             "closes_at": "2026-12-01T12:00:00+08:00", "issued_at": "2026-12-01T10:00:00+08:00"},
            {"window_id": "LW-W2", "label": "改版/撤回窗口", "opens_at": "2026-12-02T09:00:00+08:00",
             "closes_at": "2026-12-02T12:00:00+08:00", "issued_at": "2026-12-02T10:00:00+08:00"},
            {"window_id": "LW-W3", "label": "重新签发窗口", "opens_at": "2026-12-03T09:00:00+08:00",
             "closes_at": "2026-12-03T12:00:00+08:00", "issued_at": "2026-12-03T10:00:00+08:00"},
        ],
        "successors": [
            {"successor_id": "SCR-LM-ONE", "name": "矩阵接手人一", "role": "原始决定具名接收人",
             "window_ids": ["LW-W1"], "registration_id": "REG-LM-1", "roster_version": "V1",
             "contact": "lm1@fic.invalid", "office": "矩阵交班室"},
            {"successor_id": "SCR-LM-TWO", "name": "矩阵接手人二", "role": "改版/撤回证书具名接收人",
             "window_ids": ["LW-W2"], "registration_id": "REG-LM-2", "roster_version": "V1",
             "contact": "lm2@fic.invalid", "office": "矩阵交班室"},
            {"successor_id": "SCR-LM-THREE", "name": "矩阵接手人三", "role": "重新签发决定具名接收人",
             "window_ids": ["LW-W3"], "registration_id": "REG-LM-3", "roster_version": "V1",
             "contact": "lm3@fic.invalid", "office": "矩阵交班室"},
        ],
        "seals": [],
        "oral_claims": [{"claim_id": "ORAL-MATRIX", "text": "标题一样，口头说沿用旧票", "used": False}],
    }


def _succ(case: dict[str, Any], sid: str) -> dict[str, Any]:
    s = next(x for x in case["successors"] if x["successor_id"] == sid)
    return {**s, "registration_digest": "matrix-registration-digest"}


def _node(cert: dict[str, Any]) -> dict[str, Any]:
    return {
        "certificate_id": cert["certificate_id"],
        "certificate_hash": cert["certificate_hash"],
        "decision_id": cert["decision"]["decision_id"],
        "proposal_no": cert["decision"]["proposal_no"],
        "revision": cert["decision"]["revision"],
        "relation": cert["decision"].get("correction", {}).get("relation"),
    }


def _binding_from_tally(*, decision_id: str, case_id: str, agenda_id: str, package: dict[str, Any],
                        eval_result: dict[str, Any], window_id: str, status: str,
                        effective_from: str, effective_to: str | None,
                        correction: dict[str, Any] | None, ballot_ids: list[str],
                        ballots: list[dict[str, Any]], rule_text: str) -> dict[str, Any]:
    tally = next(t for t in eval_result["tallies"] if t["proposal_id"] == PROPOSAL)
    return make_decision_binding(
        decision_id=decision_id, case_id=case_id, agenda_id=agenda_id,
        proposal_no=PROPOSAL, title=TITLE, term_id="TERM-LINEAGE",
        round_id=eval_result["round_id"], revision=package["revision"], window_id=window_id,
        status=status, effective_from=effective_from, effective_to=effective_to,
        authorization_id=decision_id, composition=package["lines"],
        approved_total=package["total_quota"], round_budget_cap=5000,
        consent_basis={
            "rule": rule_text,
            "valid_ballot_count": eval_result["valid_ballot_count"],
            "majority_threshold": eval_result["majority_threshold"],
            "support_count": tally["count"],
            "support_ballot_ids": tally["ballot_ids"],
            "pivotal_ballot_ids": [],
        },
        ballot_evidence=[ballot_ref(next(b for b in ballots if b["ballot_id"] == bid)) for bid in ballot_ids],
        source_evidence=[{"path": "renovote/lineage.py", "sha256": "synthetic-matrix-source"}],
        validity_rule=rule_text, correction=correction,
    )


def run_correction_matrix(out_dir: str | Path) -> dict[str, Any]:
    out_dir = Path(out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    case = _case()
    book = HandoverBook(out_dir / "book")
    book.save_case(case)
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: Any = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})
        if not ok:
            raise AssertionError(f"{name}: {detail}")

    # 1) Original valid same-number decision: M1-M3 are exactly the threshold.
    pkg0 = _package("rev-1", "WAL-ORIG", 1000)
    ballots0 = [_ballot("M1"), _ballot("M2"), _ballot("M3"),
                _ballot("MX1", proposal_id="P-OTHER", signed_at="2026-12-01T09:05"),
                _ballot("MX2", proposal_id="P-OTHER", signed_at="2026-12-01T09:06")]
    ev0 = evaluate_round(ballots0, [pkg0], _round_cfg("HM-LINEAGE-R1"), verify_sigs=False)
    auth0 = ev0["authorizations"][0]
    binding0 = make_decision_binding(
        decision_id=auth0["authorization_id"], case_id="MATRIX-ORIGINAL", agenda_id="LM-AG-01",
        proposal_no=PROPOSAL, title=TITLE, term_id="TERM-LINEAGE", round_id="HM-LINEAGE-R1",
        revision="rev-1", window_id="LW-W1", status="effective",
        effective_from="2026-12-01T10:00:00+08:00", effective_to=None,
        authorization_id=auth0["authorization_id"], composition=pkg0["lines"],
        approved_total=1000, round_budget_cap=5000, consent_basis=auth0["consent_basis"],
        ballot_evidence=[ballot_ref(b) for b in ballots0[:3]], source_evidence=[],
        validity_rule="合成矩阵原始轮：5 票中 M1-M3 命中，严格门槛 3。",
    )
    agenda0 = {"agenda_order": 1, "agenda_id": "LM-AG-01", "case_id": "MATRIX-ORIGINAL", "title": TITLE}
    cert0 = issue_certificate(case=case, agenda=agenda0, decision=binding0,
                               successor=_succ(case, "SCR-LM-ONE"), window=case["windows"][0],
                               attachments=[], issued_at=case["windows"][0]["issued_at"],
                               certificate_id="HC-LINEAGE-01-ORIGINAL")
    book.add_certificate(cert0)
    book.write_certificate_page(cert0, instrument_id="GAZETTE-LINEAGE-MATRIX", entry_no=1,
                                page_id="PAGE-LINEAGE-01")
    check("original_cert_verifies", verify_certificate(cert0, MATRIX_KEY)["ok"])

    # 2) Revision: changed package is supported by a separate current cohort.
    pkg1 = _package("rev-2", "WAL-REVISED", 900)
    ballots1 = [_ballot("R1", revision="rev-2", signed_at="2026-12-02T09:10"),
                _ballot("R2", revision="rev-2", signed_at="2026-12-02T09:11"),
                _ballot("R3", revision="rev-2", signed_at="2026-12-02T09:12"),
                _ballot("R4", revision="rev-2", signed_at="2026-12-02T09:13"),
                _ballot("RX1", revision="rev-1", signed_at="2026-12-02T09:14")]
    ev1 = evaluate_round(ballots1, [pkg1], _round_cfg("HM-LINEAGE-R2"), verify_sigs=False)
    auth1 = ev1["authorizations"][0]
    correction_rev = {
        "relation": "revision",
        "predecessor_certificate_id": cert0["certificate_id"],
        "predecessor_decision_id": binding0["decision_id"],
        "predecessor_binding_digest": binding0["decision_digest"],
        "change_summary": "WAL-ORIG/1000 改为 WAL-REVISED/900；以第二轮新票 R1-R4 计票。",
        "no_consent_transfer": True,
    }
    binding1 = make_decision_binding(
        decision_id=auth1["authorization_id"], case_id="MATRIX-REVISION", agenda_id="LM-AG-02",
        proposal_no=PROPOSAL, title=TITLE, term_id="TERM-LINEAGE", round_id="HM-LINEAGE-R2",
        revision="rev-2", window_id="LW-W2", status="effective_revision",
        effective_from=case["windows"][1]["opens_at"], effective_to=None,
        authorization_id=auth1["authorization_id"], composition=pkg1["lines"],
        approved_total=900, round_budget_cap=5000, consent_basis=auth1["consent_basis"],
        ballot_evidence=[ballot_ref(b) for b in ballots1[:4]], source_evidence=[],
        validity_rule="改版作为当前修订绑定 R1-R4；不借用原始 M1-M3。", correction=correction_rev,
    )
    agenda1 = {"agenda_order": 2, "agenda_id": "LM-AG-02", "case_id": "MATRIX-REVISION", "title": TITLE}
    cert1 = issue_certificate(case=case, agenda=agenda1, decision=binding1,
                              successor=_succ(case, "SCR-LM-TWO"), window=case["windows"][1],
                              attachments=[], issued_at=case["windows"][1]["issued_at"],
                              certificate_id="HC-LINEAGE-02-REVISION", correction_chain=[_node(cert0)])
    book.add_certificate(cert1)
    book.write_certificate_page(cert1, instrument_id="GAZETTE-LINEAGE-MATRIX", entry_no=2,
                                page_id="PAGE-LINEAGE-02")
    check("revision_cert_verifies", verify_certificate(cert1, MATRIX_KEY)["ok"])
    check("revision_uses_distinct_ballots",
          {b["ballot_id"] for b in binding1["ballot_evidence"]}.isdisjoint(
              {b["ballot_id"] for b in binding0["ballot_evidence"]}))

    # 3) Withdrawal: remove pivotal M3 under the sealed round's fixed threshold 3.
    ballots_w = [b for b in ballots0 if b["ballot_id"] != "M3"]
    ev_w = evaluate_round(ballots_w, [pkg0], _round_cfg("HM-LINEAGE-R1"), verify_sigs=False,
                          threshold_override=3, threshold_basis="fixed_sealed_threshold_3")
    tally_w = next(t for t in ev_w["tallies"] if t["proposal_id"] == PROPOSAL)
    check("withdrawal_collapses_original", tally_w["count"] == 2 and ev_w["authorizations"] == [],
          {"count": tally_w["count"], "auth": ev_w["authorized_proposal_keys"]})
    correction_wd = {
        "relation": "withdrawal",
        "predecessor_certificate_id": cert0["certificate_id"],
        "predecessor_decision_id": binding0["decision_id"],
        "predecessor_binding_digest": binding0["decision_digest"],
        "withdrawn_ballot_id": "M3",
        "fixed_threshold": 3,
        "after_count": tally_w["count"],
        "effect": "原始 rev-1 在撤回关键同意后失效；撤回证书仍绑定原票与适用轮次，供查回。",
    }
    binding_w = _binding_from_tally(
        decision_id=f"{binding0['decision_id']}-WITHDRAWN", case_id="MATRIX-WITHDRAWAL",
        agenda_id="LM-AG-03", package=pkg0, eval_result=ev_w, window_id="LW-W2",
        status="withdrawn_no_longer_effective",
        effective_from=case["windows"][1]["opens_at"], effective_to=case["windows"][2]["opens_at"],
        correction=correction_wd, ballot_ids=["M1", "M2", "M3"], ballots=ballots0,
        rule_text="撤回突变复核：M3 被撤，固定门槛 3 不随分母缩小；2/3 支持，无授权。",
    )
    agenda_w = {"agenda_order": 3, "agenda_id": "LM-AG-03", "case_id": "MATRIX-WITHDRAWAL", "title": TITLE}
    cert_w = issue_certificate(case=case, agenda=agenda_w, decision=binding_w,
                               successor=_succ(case, "SCR-LM-TWO"), window=case["windows"][1],
                               attachments=[], issued_at=case["windows"][1]["issued_at"],
                               certificate_id="HC-LINEAGE-03-WITHDRAWAL", correction_chain=[_node(cert0)])
    book.add_certificate(cert_w)
    book.write_certificate_page(cert_w, instrument_id="GAZETTE-LINEAGE-MATRIX", entry_no=3,
                                page_id="PAGE-LINEAGE-03")
    check("withdrawal_cert_verifies", verify_certificate(cert_w, MATRIX_KEY)["ok"])

    # 4) Reissue after withdrawal: fresh cohort N1-N4 reaches threshold 4 of 6.
    pkg_r = _package("rev-2-reissue", "WAL-REISSUED", 1100)
    ballots_r = [_ballot("N1", revision="rev-2-reissue", signed_at="2026-12-03T09:10"),
                 _ballot("N2", revision="rev-2-reissue", signed_at="2026-12-03T09:11"),
                 _ballot("N3", revision="rev-2-reissue", signed_at="2026-12-03T09:12"),
                 _ballot("N4", revision="rev-2-reissue", signed_at="2026-12-03T09:13"),
                 _ballot("NX1", revision="rev-2-reissue", proposal_id="P-OTHER", signed_at="2026-12-03T09:14"),
                 _ballot("NX2", revision="rev-2-reissue", proposal_id="P-OTHER", signed_at="2026-12-03T09:15")]
    ev_r = evaluate_round(ballots_r, [pkg_r], _round_cfg("HM-LINEAGE-R3"), verify_sigs=False)
    auth_r = ev_r["authorizations"][0]
    correction_ri = {
        "relation": "reissue",
        "predecessor_certificate_id": cert_w["certificate_id"],
        "predecessor_decision_id": binding_w["decision_id"],
        "predecessor_binding_digest": binding_w["decision_digest"],
        "root_original_certificate_id": cert0["certificate_id"],
        "fresh_ballot_ids": ["N1", "N2", "N3", "N4"],
        "no_borrowed_old_consent": True,
        "effect": "撤回后按新投票事件重新签发；只绑定 N1-N4 与第三窗口。",
    }
    binding_r = make_decision_binding(
        decision_id=auth_r["authorization_id"], case_id="MATRIX-REISSUE", agenda_id="LM-AG-04",
        proposal_no=PROPOSAL, title=TITLE, term_id="TERM-LINEAGE", round_id="HM-LINEAGE-R3",
        revision="rev-2-reissue", window_id="LW-W3", status="effective_reissued",
        effective_from=case["windows"][2]["opens_at"], effective_to=None,
        authorization_id=auth_r["authorization_id"], composition=pkg_r["lines"],
        approved_total=1100, round_budget_cap=5000, consent_basis=auth_r["consent_basis"],
        ballot_evidence=[ballot_ref(b) for b in ballots_r[:4]], source_evidence=[],
        validity_rule="重新签发是新投票事件：6 票门槛 4，N1-N4 恰好通过；旧 M 票不得沿用。",
        correction=correction_ri,
    )
    agenda_r = {"agenda_order": 4, "agenda_id": "LM-AG-04", "case_id": "MATRIX-REISSUE", "title": TITLE}
    cert_r = issue_certificate(case=case, agenda=agenda_r, decision=binding_r,
                               successor=_succ(case, "SCR-LM-THREE"), window=case["windows"][2],
                               attachments=[], issued_at=case["windows"][2]["issued_at"],
                               certificate_id="HC-LINEAGE-04-REISSUE",
                               correction_chain=[_node(cert_w), _node(cert0)])
    book.add_certificate(cert_r)
    book.write_certificate_page(cert_r, instrument_id="GAZETTE-LINEAGE-MATRIX", entry_no=4,
                                page_id="PAGE-LINEAGE-04")
    check("reissue_cert_verifies", verify_certificate(cert_r, MATRIX_KEY)["ok"])
    check("reissue_uses_fresh_cohort_only",
          {b["ballot_id"] for b in binding_r["ballot_evidence"]} == {"N1", "N2", "N3", "N4"}
          and {b["ballot_id"] for b in binding_r["ballot_evidence"]}.isdisjoint(
              {b["ballot_id"] for b in binding0["ballot_evidence"]}))

    # Graph traversal and anti-title/anti-oral guard.
    by_id = {c["certificate_id"]: c for c in book.certificates}
    reissue_links = [n["certificate_id"] for n in cert_r["correction_chain"]]
    check("reissue_chain_reaches_withdrawal_and_original",
          cert_w["certificate_id"] in reissue_links and cert0["certificate_id"] in reissue_links,
          reissue_links)
    all_evidence_ids = {b["ballot_id"] for c in book.certificates for b in c["decision"]["ballot_evidence"]}
    check("oral_claim_never_bound_as_ballot", "ORAL-MATRIX" not in all_evidence_ids
          and all(not c["decision"].get("oral_consent_used") for c in book.certificates))
    book_verify = book.verify_book(case)
    check("matrix_book_chain_pages_verify", book_verify["ok"], book_verify)

    report = {
        "proposal_no": PROPOSAL,
        "title": TITLE,
        "book_dir": str(book.root),
        "certificates": [c["certificate_id"] for c in book.certificates],
        "correction_graph": {
            cert0["certificate_id"]: [],
            cert1["certificate_id"]: [cert0["certificate_id"]],
            cert_w["certificate_id"]: [cert0["certificate_id"]],
            cert_r["certificate_id"]: [cert_w["certificate_id"], cert0["certificate_id"]],
        },
        "ballot_cohorts": {
            "original": ["M1", "M2", "M3"],
            "revision": ["R1", "R2", "R3", "R4"],
            "withdrawal_bound_original": ["M1", "M2", "M3"],
            "reissue": ["N1", "N2", "N3", "N4"],
        },
        "checks": checks,
        "all_checks_passed": all(c["ok"] for c in checks),
        "book_verification": book_verify,
    }
    dump_json(out_dir / "correction_matrix_report.json", report)
    return report
