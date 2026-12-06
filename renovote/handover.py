"""Named handover certificates and the two-window handover ledger.

This module answers the central handover question operationally: a same-number
proposal or identical title does not transfer consent.  Every certificate binds
one named successor, one open window, one exact decision revision, the actual
signed ballots/composition and a correction chain when a revision/withdrawal/
reissue exists.  The ledger writes HTML pages and a hash-chained book; a whole
volume can be publicly sealed only by the whole-volume seal in its authorized
window, while per-item seals can never prove complete-volume integrity.
"""
from __future__ import annotations

import copy
import hashlib
import hmac
import json
import shutil
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from .crypto import (
    canonical,
    chain_hash,
    hmac_hex,
    sha256_obj,
    sha256_text,
    verify_chain,
    verify_signature,
)
from .engine import authorization_for_proposal, evaluate_round, now_iso
from .gitworktree import ensure_current_tally_worktree, run_python_checks
from .handover_pages import render_certificate_page, render_notice_page, render_volume_page
from .late import run_late_branch
from .repository import DEFAULT_DATA_DIR, DEFAULT_OUT_DIR, DataBundle, dump_json, load_json
from .store import Store

HANDOVER_CASE_PATH = DEFAULT_DATA_DIR / "handover" / "handover_case.json"
NOTARY_DESK_ID = "NOTARY-HANDOVER-2184"
SHIFT_ID = "HANDOVER-2026-12-06"
MUTATION_AT = "2026-12-06T11:10:00+08:00"
REGISTRY_AMENDED_AT = "2026-12-06T11:20:00+08:00"
VOLUME_COMPILED_AT = "2026-12-06T16:10:00+08:00"


class HandoverError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Small evidence helpers
# ---------------------------------------------------------------------------

def load_handover_case(data_dir: str | Path = DEFAULT_DATA_DIR) -> dict[str, Any]:
    path = Path(data_dir) / "handover" / "handover_case.json"
    return load_json(path)


def hash_file(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def file_ref(repo_root: str | Path, rel_path: str) -> dict[str, Any]:
    path = Path(repo_root) / rel_path
    return {"path": rel_path, "bytes": path.stat().st_size, "sha256": hash_file(path)}


def ballot_ref(ballot: dict[str, Any]) -> dict[str, Any]:
    return {
        "ballot_id": ballot["ballot_id"],
        "group_id": ballot.get("group_id"),
        "group_name": ballot.get("group_name"),
        "kind": ballot.get("kind"),
        "signed_at": ballot.get("signed_at"),
        "ballot_sha256": sha256_obj(ballot),
        "signature_sha256": sha256_text(ballot.get("signature", "")),
    }


def find_agenda(case: dict[str, Any], agenda_id: str) -> dict[str, Any]:
    return _find_by_id(case["agenda"], "agenda_id", agenda_id)


def find_successor(case: dict[str, Any], successor_id: str) -> dict[str, Any]:
    return _find_by_id(case["successors"], "successor_id", successor_id)


def find_window(case: dict[str, Any], window_id: str) -> dict[str, Any]:
    return _find_by_id(case["windows"], "window_id", window_id)


def find_seal(case: dict[str, Any], seal_id: str) -> dict[str, Any]:
    return _find_by_id(case["seals"], "seal_id", seal_id)


def _find_by_id(rows: list[dict[str, Any]], id_key: str, value: str) -> dict[str, Any]:
    for row in rows:
        if row.get(id_key) == value:
            return row
    raise HandoverError(f"handover case {id_key} has no object {value!r}")


def assert_issued_within_window(window: dict[str, Any], issued_at: str) -> None:
    """Reject certificates timestamped outside the window's published open interval."""
    at = datetime.fromisoformat(issued_at)
    opens = datetime.fromisoformat(window["opens_at"])
    closes = datetime.fromisoformat(window["closes_at"])
    if not (opens <= at <= closes):
        raise HandoverError(
            f"issued_at {issued_at} is outside window {window['window_id']} "
            f"[{window['opens_at']}, {window['closes_at']}]"
        )


def collect_attachments(agenda: dict[str, Any], repo_root: str | Path) -> list[dict[str, Any]]:
    allowed = set(agenda.get("allowed_attachment_kinds", []))
    records: list[dict[str, Any]] = []
    for att in agenda.get("attachments", []):
        kind = att["kind"]
        if kind not in allowed:
            raise HandoverError(
                f"agenda {agenda['agenda_id']} may not attach kind {kind!r}; "
                f"allowed={sorted(allowed)}"
            )
        path = Path(repo_root) / att["path"]
        if not path.is_file():
            raise HandoverError(f"attachment for {agenda['agenda_id']} missing: {path}")
        records.append(
            {
                "kind": kind,
                "path": att["path"],
                "label": att.get("label", att["path"]),
                "bytes": path.stat().st_size,
                "sha256": hash_file(path),
            }
        )
    return records


def registration_record(successor: dict[str, Any], *, version: str, at: str,
                        contact: str | None = None, office: str | None = None) -> dict[str, Any]:
    record = {
        "registration_id": successor["registration_id"],
        "successor_id": successor["successor_id"],
        "name": successor["name"],
        "role": successor["role"],
        "term_id": successor.get("term_id"),
        "window_ids": list(successor.get("window_ids", [])),
        "roster_version": version,
        "contact": contact if contact is not None else successor.get("contact"),
        "office": office if office is not None else successor.get("office"),
        "updated_at": at,
    }
    record["registration_digest"] = sha256_obj(
        {k: v for k, v in record.items() if k != "registration_digest"}
    )
    return record


def successor_snapshot(successor: dict[str, Any], registration: dict[str, Any]) -> dict[str, Any]:
    return {
        "successor_id": successor["successor_id"],
        "name": successor["name"],
        "role": successor["role"],
        "term_id": successor.get("term_id"),
        "window_ids": list(successor.get("window_ids", [])),
        "registration_id": registration["registration_id"],
        "roster_version": registration["roster_version"],
        "registration_digest": registration["registration_digest"],
        "contact": registration.get("contact"),
        "office": registration.get("office"),
    }


# ---------------------------------------------------------------------------
# Certificate construction and verification
# ---------------------------------------------------------------------------

def make_decision_binding(
    *,
    decision_id: str,
    case_id: str,
    agenda_id: str,
    proposal_no: str,
    title: str,
    term_id: str,
    round_id: str,
    revision: str,
    window_id: str,
    status: str,
    effective_from: str | None,
    effective_to: str | None,
    authorization_id: str,
    composition: list[dict[str, Any]],
    approved_total: int,
    round_budget_cap: int | None,
    consent_basis: dict[str, Any],
    ballot_evidence: list[dict[str, Any]],
    source_evidence: list[dict[str, Any]],
    validity_rule: str,
    correction: dict[str, Any] | None = None,
    amendment_basis: dict[str, Any] | None = None,
    tally_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    binding: dict[str, Any] = {
        "decision_id": decision_id,
        "case_id": case_id,
        "agenda_id": agenda_id,
        "proposal_no": proposal_no,
        "title": title,
        "term_id": term_id,
        "round_id": round_id,
        "revision": revision,
        "status": status,
        "applicable_window_id": window_id,
        "effective_from": effective_from,
        "effective_to": effective_to,
        "authorization_id": authorization_id,
        "composition": composition,
        "approved_total": approved_total,
        "round_budget_cap": round_budget_cap,
        "consent_basis": consent_basis,
        "ballot_evidence": ballot_evidence,
        "source_evidence": source_evidence,
        "validity_rule": validity_rule,
    }
    if amendment_basis is not None:
        binding["amendment_basis"] = amendment_basis
    if tally_override is not None:
        binding["tally_override"] = tally_override
    if correction is not None:
        binding["correction"] = correction
    binding["decision_digest"] = sha256_obj(
        {k: v for k, v in binding.items() if k != "decision_digest"}
    )
    return binding


def issue_certificate(
    *,
    case: dict[str, Any],
    agenda: dict[str, Any],
    decision: dict[str, Any],
    successor: dict[str, Any],
    window: dict[str, Any],
    attachments: list[dict[str, Any]],
    issued_at: str,
    certificate_id: str | None = None,
    correction_chain: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    shift = case["shift"]
    cert_id = certificate_id or (
        f"HC-{shift['shift_id']}-{agenda['agenda_id']}-{decision['revision'].upper().replace('@', '-')}"
    )
    if window.get("window_id") not in successor.get("window_ids", []):
        raise HandoverError(
            f"successor {successor.get('successor_id')} is not assigned to window "
            f"{window.get('window_id')}; certificate cannot be issued to an absent recipient"
        )
    assert_issued_within_window(window, issued_at)
    cert = {
        "schema": "renovote.named_handover_certificate/v1",
        "certificate_id": cert_id,
        "certificate_kind": "named_handover_decision",
        "notary_desk_id": NOTARY_DESK_ID,
        "shift_id": shift["shift_id"],
        "issued_at": issued_at,
        "agenda_order": agenda["agenda_order"],
        "agenda_id": agenda["agenda_id"],
        "case_id": agenda["case_id"],
        "agenda_title": agenda["title"],
        "decision": decision,
        "correction_chain": correction_chain or [],
        "named_successor": successor,
        "window": {
            "window_id": window["window_id"],
            "label": window["label"],
            "opens_at": window["opens_at"],
            "closes_at": window["closes_at"],
        },
        "attachments": attachments,
        "anti_borrowing_policy": (
            "Same proposal number or identical title is only an index. A certificate may "
            "consume only signed ballots and the published round/policy bound to its exact "
            "revision/window. Oral endorsements and prior-term consent are never transferable."
        ),
        "seal_endorsements": [],
    }
    core = {k: v for k, v in cert.items() if k not in ("certificate_hash", "notary_seal", "seal_endorsements")}
    cert["certificate_hash"] = sha256_obj(core)
    notary_key = case["keys"]["notary_hmac_key"]
    cert["notary_seal"] = {
        "alg": "HMAC-SHA256",
        "key_ref": "notary_hmac_key",
        "code": hmac_hex(
            notary_key,
            f"{cert['certificate_id']}|{cert['certificate_hash']}|"
            f"{successor['successor_id']}|{decision['decision_digest']}",
        ),
    }
    return cert


def verify_certificate(
    cert: dict[str, Any],
    notary_key: str,
    *,
    repo_root: str | Path | None = None,
    seal_key_by_ref: dict[str, str] | None = None,
) -> dict[str, Any]:
    problems: list[str] = []
    checks: dict[str, Any] = {}

    core = {
        k: v for k, v in cert.items()
        if k not in ("certificate_hash", "notary_seal", "seal_endorsements")
    }
    hash_ok = sha256_obj(core) == cert.get("certificate_hash")
    checks["certificate_hash_ok"] = hash_ok
    if not hash_ok:
        problems.append("certificate core hash mismatch")

    seal_message = (
        f"{cert.get('certificate_id')}|{cert.get('certificate_hash')}|"
        f"{cert.get('named_successor', {}).get('successor_id')}|"
        f"{cert.get('decision', {}).get('decision_digest')}"
    )
    expected_notary_seal = hmac_hex(notary_key, seal_message)
    seal_ok = hmac.compare_digest(expected_notary_seal, cert.get("notary_seal", {}).get("code", ""))
    checks["notary_seal_ok"] = seal_ok
    if not seal_ok:
        problems.append("notary HMAC seal invalid")

    decision = cert.get("decision") or {}
    decision_core = {k: v for k, v in decision.items() if k != "decision_digest"}
    decision_ok = sha256_obj(decision_core) == decision.get("decision_digest")
    checks["decision_digest_ok"] = decision_ok
    if not decision_ok:
        problems.append("decision binding digest mismatch")

    if repo_root is not None:
        attachment_problems: list[str] = []
        for att in cert.get("attachments", []):
            path = Path(repo_root) / att["path"]
            if not path.is_file() or hash_file(path) != att.get("sha256"):
                attachment_problems.append(att["path"])
        checks["attachments_ok"] = not attachment_problems
        if attachment_problems:
            problems.append(f"attachment hash/path mismatch: {attachment_problems}")

    endorsement_checks = []
    for end in cert.get("seal_endorsements", []):
        payload = {k: v for k, v in end.items() if k != "seal_code"}
        key_ref = end.get("key_ref")
        key = (seal_key_by_ref or {}).get(key_ref)
        ok = bool(key) and verify_signature(key, payload, end.get("seal_code", ""))
        endorsement_checks.append({"endorsement_id": end.get("endorsement_id"), "ok": ok})
        if not ok:
            problems.append(f"invalid seal endorsement {end.get('endorsement_id')}")
    checks["endorsements"] = endorsement_checks

    return {"ok": not problems, "problems": problems, "checks": checks}


def make_seal_endorsement(
    seal: dict[str, Any],
    cert: dict[str, Any],
    *,
    window_id: str,
    issued_at: str,
    seal_key: str,
) -> dict[str, Any]:
    payload = {
        "endorsement_id": f"END-{seal['seal_id']}-{cert['certificate_id']}",
        "seal_id": seal["seal_id"],
        "seal_text": seal["seal_text"],
        "seal_kind": seal["seal_kind"],
        "holder_id": seal["holder_id"],
        "key_ref": seal["key_ref"],
        "window_id": window_id,
        "agenda_id": cert["agenda_id"],
        "case_id": cert["case_id"],
        "certificate_id": cert["certificate_id"],
        "certificate_hash": cert["certificate_hash"],
        "scope": seal.get("scope"),
        "issued_at": issued_at,
    }
    return {**payload, "seal_code": hmac_hex(seal_key, canonical(payload))}


def seal_volume(
    volume: dict[str, Any],
    seal: dict[str, Any],
    *,
    window_id: str,
    issued_at: str,
    seal_key: str,
) -> dict[str, Any]:
    """Apply the whole-volume seal, enforcing kind and single-window scope."""
    if seal.get("seal_kind") != "whole_volume":
        raise HandoverError(
            f"seal {seal.get('seal_id')} is {seal.get('seal_kind')}; "
            "item seals cannot prove complete-volume integrity"
        )
    allowed_window = seal.get("available_window_id")
    if window_id != allowed_window:
        raise HandoverError(
            f"whole-volume seal {seal['seal_id']} is usable only in {allowed_window}, "
            f"not {window_id}"
        )
    payload = {
        "volume_id": volume["volume_id"],
        "shift_id": volume["shift_id"],
        "volume_root": volume["volume_root"],
        "seal_id": seal["seal_id"],
        "seal_text": seal["seal_text"],
        "holder_id": seal["holder_id"],
        "window_id": window_id,
        "issued_at": issued_at,
    }
    volume["whole_volume_seal"] = {**payload, "seal_code": hmac_hex(seal_key, canonical(payload))}
    return volume["whole_volume_seal"]


# ---------------------------------------------------------------------------
# Hash-chained handover book / ledger
# ---------------------------------------------------------------------------

class HandoverBook:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.pages_dir = self.root / "pages"
        self.root.mkdir(parents=True, exist_ok=True)
        self.pages_dir.mkdir(parents=True, exist_ok=True)
        self.certificates_path = self.root / "certificates.json"
        self.instruments_path = self.root / "instruments.json"
        self.agenda_path = self.root / "agenda.json"
        self.roster_path = self.root / "roster.json"
        self.seals_path = self.root / "seals.json"
        self.case_snapshot_path = self.root / "case_snapshot.json"
        self.volume_path = self.root / "volume.json"
        self.notice_path = self.root / "council_notice.json"
        self.chain_path = self.root / "chain.jsonl"
        self.page_index_path = self.pages_dir / "index.json"

    @staticmethod
    def _read(path: Path, default: Any) -> Any:
        if not path.exists():
            return default
        return load_json(path)

    @staticmethod
    def _write(path: Path, value: Any) -> None:
        dump_json(path, value)

    @property
    def certificates(self) -> list[dict[str, Any]]:
        return self._read(self.certificates_path, [])

    @property
    def instruments(self) -> list[dict[str, Any]]:
        return self._read(self.instruments_path, [])

    @property
    def page_records(self) -> list[dict[str, Any]]:
        return self._read(self.page_index_path, [])

    def chain_events(self) -> list[dict[str, Any]]:
        if not self.chain_path.exists():
            return []
        return [json.loads(line) for line in self.chain_path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def append_event(self, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        events = self.chain_events()
        prev_hash = events[-1]["hash"] if events else "GENESIS"
        body = {"seq": len(events), "at": now_iso(), "event_type": event_type, "payload": payload}
        event = dict(body)
        event["prev_hash"] = prev_hash
        event["hash"] = chain_hash(prev_hash, body)
        with self.chain_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
        return event

    def verify_chain(self) -> tuple[bool, str]:
        return verify_chain(self.chain_events())

    def save_case(self, case: dict[str, Any]) -> None:
        self._write(self.case_snapshot_path, case)
        self._write(self.agenda_path, case.get("agenda", []))
        self._write(self.roster_path, case.get("successors", []))
        self._write(self.seals_path, case.get("seals", []))

    def add_certificate(self, cert: dict[str, Any]) -> None:
        certs = self.certificates
        if any(c["certificate_id"] == cert["certificate_id"] for c in certs):
            raise HandoverError(f"duplicate certificate {cert['certificate_id']}")
        certs.append(cert)
        self._write(self.certificates_path, certs)
        self.append_event(
            "handover_certificate_issued",
            {
                "certificate_id": cert["certificate_id"],
                "agenda_id": cert["agenda_id"],
                "case_id": cert["case_id"],
                "proposal": f"{cert['decision']['proposal_no']}@{cert['decision']['revision']}",
                "successor_id": cert["named_successor"]["successor_id"],
                "window_id": cert["window"]["window_id"],
                "certificate_hash": cert["certificate_hash"],
            },
        )

    def replace_certificate(self, cert: dict[str, Any]) -> None:
        certs = self.certificates
        for i, old in enumerate(certs):
            if old["certificate_id"] == cert["certificate_id"]:
                certs[i] = cert
                break
        else:
            raise HandoverError(f"certificate not found: {cert['certificate_id']}")
        self._write(self.certificates_path, certs)

    def add_endorsement(self, cert: dict[str, Any], endorsement: dict[str, Any]) -> dict[str, Any]:
        cert.setdefault("seal_endorsements", []).append(endorsement)
        self.replace_certificate(cert)
        self.append_event(
            "handover_item_seal_endorsed",
            {
                "certificate_id": cert["certificate_id"],
                "endorsement_id": endorsement["endorsement_id"],
                "seal_id": endorsement["seal_id"],
                "window_id": endorsement["window_id"],
            },
        )
        return cert

    def write_certificate_page(
        self, cert: dict[str, Any], *, instrument_id: str, entry_no: int, page_id: str | None = None
    ) -> dict[str, Any]:
        page_id = page_id or f"PAGE-{cert['agenda_id']}-{cert['decision']['revision'].upper()}"
        rendered = render_certificate_page(cert, page_id=page_id, instrument_id=instrument_id, entry_no=entry_no)
        html_path = self.pages_dir / f"{page_id}.html"
        html_path.write_text(rendered, encoding="utf-8")
        record = {
            "page_id": page_id,
            "kind": "certificate_page",
            "certificate_id": cert["certificate_id"],
            "agenda_id": cert["agenda_id"],
            "html_path": str(html_path.relative_to(self.root)),
            "page_hash": sha256_text(rendered),
            "generated_at": now_iso(),
        }
        pages = self.page_records
        pages = [p for p in pages if p.get("page_id") != page_id]
        pages.append(record)
        self._write(self.page_index_path, pages)
        self.append_event(
            "ledger_page_written",
            {"page_id": page_id, "certificate_id": cert["certificate_id"], "page_hash": record["page_hash"]},
        )
        return record

    def save_instrument(self, instrument: dict[str, Any]) -> None:
        instruments = self.instruments
        instruments = [i for i in instruments if i["instrument_id"] != instrument["instrument_id"]]
        instruments.append(instrument)
        self._write(self.instruments_path, instruments)
        self.append_event(
            "effective_instrument_issued",
            {"instrument_id": instrument["instrument_id"], "entry_count": len(instrument["entries"]),
             "entry_root": instrument.get("entry_root")},
        )

    def write_volume(self, volume: dict[str, Any]) -> dict[str, Any]:
        page_id = f"PAGE-{volume['volume_id']}"
        rendered = render_volume_page(volume, page_id=page_id)
        html_path = self.pages_dir / f"{page_id}.html"
        html_path.write_text(rendered, encoding="utf-8")
        page_record = {
            "page_id": page_id,
            "kind": "volume_page",
            "volume_id": volume["volume_id"],
            "html_path": str(html_path.relative_to(self.root)),
            "page_hash": sha256_text(rendered),
            "generated_at": now_iso(),
        }
        pages = self.page_records
        pages = [p for p in pages if p.get("page_id") != page_id]
        pages.append(page_record)
        self._write(self.page_index_path, pages)
        volume["volume_page"] = page_record
        self._write(self.volume_path, volume)
        self.append_event(
            "complete_volume_compiled",
            {"volume_id": volume["volume_id"], "volume_root": volume["volume_root"],
             "whole_seal": bool(volume.get("whole_volume_seal")), "page_hash": page_record["page_hash"]},
        )
        return page_record

    def write_notice(self, notice: dict[str, Any]) -> Path:
        rendered = render_notice_page(notice)
        html_path = self.root / "council_complete_handover_notice.html"
        html_path.write_text(rendered, encoding="utf-8")
        notice["notice_page_path"] = str(html_path.relative_to(self.root))
        self._write(self.notice_path, notice)
        self.append_event(
            "council_handover_notice_written",
            {"notice_id": notice["notice_id"],
             "publication_accepted_by_council": notice["publication_accepted_by_council"]},
        )
        return html_path

    def status_report(self) -> dict[str, Any]:
        agenda = self._read(self.agenda_path, [])
        certs = self.certificates
        pages = self.page_records
        cert_by_agenda = {c["agenda_id"]: c for c in certs}
        page_by_cert = {p.get("certificate_id"): p for p in pages if p.get("kind") == "certificate_page"}
        accepted, pending = [], []
        for item in sorted(agenda, key=lambda x: x["agenda_order"]):
            cert = cert_by_agenda.get(item["agenda_id"])
            if cert is None:
                pending.append({
                    "agenda_order": item["agenda_order"], "agenda_id": item["agenda_id"],
                    "case_id": item.get("case_id"), "title": item["title"],
                    "proposal_no": item.get("proposal_no"), "revision": item.get("revision"),
                    "window_id": item.get("window_id"),
                    "reason_codes": item.get("pending_reason_codes", ["NO_NAMED_CERTIFICATE"]),
                    "reason": item.get("pending_reason", "no valid real certificate was presented for this agenda item"),
                })
            else:
                succ = cert["named_successor"]
                accepted.append({
                    "agenda_order": item["agenda_order"], "agenda_id": item["agenda_id"],
                    "case_id": cert.get("case_id"), "certificate_id": cert["certificate_id"],
                    "proposal_no": cert["decision"]["proposal_no"],
                    "revision": cert["decision"]["revision"],
                    "decision_digest": cert["decision"]["decision_digest"],
                    "successor_id": succ["successor_id"], "successor_name": succ["name"],
                    "window_id": cert["window"]["window_id"], "delivered_at": cert["issued_at"],
                    "page": page_by_cert.get(cert["certificate_id"], {}).get("html_path"),
                })
        volume = self._read(self.volume_path, None)
        notice = self._read(self.notice_path, None)
        return {
            "book": str(self.root),
            "shift_id": (self._read(self.case_snapshot_path, {}) or {}).get("shift", {}).get("shift_id"),
            "accepted_count": len(accepted),
            "pending_count": len(pending),
            "accepted": accepted,
            "pending": pending,
            "complete_volume": None if volume is None else {
                "volume_id": volume.get("volume_id"), "volume_root": volume.get("volume_root"),
                "whole_volume_sealed": bool(volume.get("whole_volume_seal")),
            },
            "council_notice": None if notice is None else {
                "notice_id": notice.get("notice_id"),
                "publication_accepted_by_council": notice.get("publication_accepted_by_council"),
                "decision": notice.get("publication_decision"),
            },
            "chain_ok": self.verify_chain()[0],
        }

    def verify_book(self, case: dict[str, Any] | None = None, *, repo_root: str | Path | None = None) -> dict[str, Any]:
        chain_ok, chain_msg = self.verify_chain()
        notary_key = case["keys"]["notary_hmac_key"] if case else None
        cert_checks = []
        for cert in self.certificates:
            if not notary_key:
                cert_checks.append({"certificate_id": cert["certificate_id"], "ok": False,
                                    "problems": ["case keys unavailable"]})
                continue
            result = verify_certificate(
                cert, notary_key, repo_root=repo_root,
                seal_key_by_ref=case["keys"] if case else None,
            )
            cert_checks.append({"certificate_id": cert["certificate_id"], **result})
        page_checks = []
        for rec in self.page_records:
            path = self.root / rec["html_path"]
            ok = path.is_file() and sha256_text(path.read_text(encoding="utf-8")) == rec.get("page_hash")
            page_checks.append({"page_id": rec["page_id"], "ok": ok})
        volume = self._read(self.volume_path, None)
        volume_ok = True
        volume_problems: list[str] = []
        if volume and volume.get("whole_volume_seal") and case:
            seal = find_seal(case, volume["whole_volume_seal"]["seal_id"])
            seal_payload = {
                k: v for k, v in volume["whole_volume_seal"].items() if k != "seal_code"
            }
            volume_ok = verify_signature(
                case["keys"][seal["key_ref"]], seal_payload,
                volume["whole_volume_seal"]["seal_code"],
            )
            if not volume_ok:
                volume_problems.append("whole volume seal invalid")
        ok = chain_ok and all(c["ok"] for c in cert_checks) and all(p["ok"] for p in page_checks) and volume_ok
        return {
            "ok": ok,
            "chain": {"ok": chain_ok, "message": chain_msg, "events": len(self.chain_events())},
            "certificates": cert_checks,
            "pages": page_checks,
            "volume_seal_ok": volume_ok if volume else None,
            "volume_problems": volume_problems,
        }


# ---------------------------------------------------------------------------
# Shared evidence context from the existing offline renovation chain
# ---------------------------------------------------------------------------

def build_shift_context(data_dir: str | Path = DEFAULT_DATA_DIR,
                        evidence_dir: str | Path | None = None) -> SimpleNamespace:
    data_dir = Path(data_dir)
    repo_root = data_dir.resolve().parent
    evidence_dir = Path(evidence_dir) if evidence_dir else data_dir.parent / "out" / "handover" / "source_evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)

    bundle = DataBundle(data_dir)
    base_eval = evaluate_round(
        bundle.ballots, bundle.proposals, bundle.round,
        ballot_key=bundle.ballot_key, verify_sigs=True,
    )
    auth_a = authorization_for_proposal(base_eval, "P-LNW", "rev-1")
    if auth_a is None:
        raise HandoverError("baseline P-LNW@rev-1 authorization missing")

    late_report = run_late_branch(data_dir, evidence_dir)
    late_store = Store(evidence_dir / "store_late").attach_keys(bundle.cabinet_key)
    auth_b = next(
        (a for a in late_store.authorizations if a["proposal_id"] == "P-LNW" and a["revision"] == "rev-2"),
        None,
    )
    if auth_b is None:
        raise HandoverError("late P-LNW@rev-2 amendment authorization missing")

    source_rel_paths = [
        "data/round.json", "data/proposals.json", "data/ballots.json",
        "data/late_alternative.json", "data/import/new_vote.json",
        "data/import/new_acceptance.json", "baseline_checks/rev.py",
        "baseline_checks/vote.py",
    ]
    source_evidence = [file_ref(repo_root, p) for p in source_rel_paths if (repo_root / p).is_file()]
    ballot_map_a = {b["ballot_id"]: b for b in bundle.ballots}
    ballot_map_b = {b["ballot_id"]: b for b in late_store.ballots}
    return SimpleNamespace(
        data_dir=data_dir,
        repo_root=repo_root,
        evidence_dir=evidence_dir,
        bundle=bundle,
        base_eval=base_eval,
        auth_a=auth_a,
        late_report=late_report,
        late_store=late_store,
        auth_b=auth_b,
        ballots_b=late_store.ballots,
        ballot_map_a=ballot_map_a,
        ballot_map_b=ballot_map_b,
        source_evidence=source_evidence,
    )


def build_decision_a(case: dict[str, Any], ctx: SimpleNamespace) -> dict[str, Any]:
    agenda = find_agenda(case, "AG-01")
    window = find_window(case, agenda["window_id"])
    support = ctx.auth_a["consent_basis"]["support_ballot_ids"]
    return make_decision_binding(
        decision_id=ctx.auth_a["authorization_id"],
        case_id=agenda["case_id"],
        agenda_id=agenda["agenda_id"],
        proposal_no=ctx.auth_a["proposal_id"],
        title=ctx.auth_a["title"],
        term_id=agenda.get("term_id", case["shift"].get("term_id", "CC-LH-22")),
        round_id=ctx.auth_a["round_id"],
        revision=ctx.auth_a["revision"],
        window_id=window["window_id"],
        status="effective_at_W1",
        effective_from=ctx.bundle.round["sealed_at"],
        effective_to=find_window(case, "HW-W2")["opens_at"],
        authorization_id=ctx.auth_a["authorization_id"],
        composition=copy.deepcopy(ctx.auth_a["approved_lines"]),
        approved_total=ctx.auth_a["approved_total"],
        round_budget_cap=ctx.auth_a["round_budget_cap"],
        consent_basis=copy.deepcopy(ctx.auth_a["consent_basis"]),
        ballot_evidence=[ballot_ref(ctx.ballot_map_a[bid]) for bid in support],
        source_evidence=copy.deepcopy(ctx.source_evidence),
        validity_rule=(
            "二十张封票中 V01–V11 同一整包/边界组合命中，严格过半门槛 11；"
            "该决定在第一轮窗口对甲案接手人有效。"
        ),
    )


def build_decision_b(case: dict[str, Any], ctx: SimpleNamespace, decision_a: dict[str, Any],
                     cert_a: dict[str, Any]) -> dict[str, Any]:
    agenda = find_agenda(case, "AG-02")
    window = find_window(case, agenda["window_id"])
    after = ctx.late_report["after_import"]["generic_tally"]
    before = ctx.late_report["before_import"]["opinion_consumption"]
    matched_ids = after["matched_ballot_ids"]
    change_summary = (
        "同一提案号 P-LNW 的修订版 rev-2：DRN 明细由 DRN-L/4200 改为 DRN-ALT/4050"
        "（135 米×30，满足 PUB-DRN-SPEC-A/B）；NLT=1500、WAL=1800 不变；"
        "整包额度 7500→7350，仍在轮次上限 10000 内。"
    )
    correction = {
        "relation": "revision",
        "predecessor_case_id": find_agenda(case, "AG-01")["case_id"],
        "predecessor_decision_id": decision_a["decision_id"],
        "predecessor_binding_digest": decision_a["decision_digest"],
        "predecessor_certificate_id": cert_a["certificate_id"],
        "predecessor_certificate_hash": cert_a["certificate_hash"],
        "change_summary": change_summary,
        "carried_ballot_ids": before["still_consumable_conditional_ballot_ids"],
        "supplementary_ballot_id": ctx.late_report["imported_new_vote"]["ballot_id"],
        "direct_pinned_not_transferable": before["direct_pinned_to_original_revision_not_transferable"],
        "window_effect": (
            f"旧 {decision_a['revision']} 在第二轮窗口开启时被修正版替代；"
            "乙案接手人只在 HW-W2 到场，只领取 rev-2 修正证书。"
        ),
    }
    strict_override = {
        "strict_fresh_round": {
            "valid_ballots": after["valid_ballots"],
            "majority_threshold": after["majority_threshold"],
            "matched_count": after["matched_count"],
            "matched_ballot_ids": matched_ids,
            "strict_fresh_majority_passes": after["strict_fresh_majority_passes"],
        },
        "strict_text": (
            f"若把 rev-2 当作全新组合严格重计：{after['matched_count']}/{after['valid_ballots']}，"
            f"门槛 {after['majority_threshold']}，未达普通过半；系统同时保留这一严格视角。"
        ),
        "policy_effect": (
            "依据 round.amendment_policy=conditional_boundary 与 PRE-6，V08–V11 的明写边界同意"
            "随合规替代延续，V21 为封票后真实验签补签；V01–V07 直签钉死 rev-1，不转移。"
        ),
    }
    return make_decision_binding(
        decision_id=ctx.auth_b["authorization_id"],
        case_id=agenda["case_id"],
        agenda_id=agenda["agenda_id"],
        proposal_no=ctx.auth_b["proposal_id"],
        title=ctx.auth_b["title"] or ctx.late_report["after_import"]["candidate"]["title"],
        term_id=agenda.get("term_id", case["shift"].get("term_id", "CC-LH-22")),
        round_id=ctx.auth_b["round_id"],
        revision=ctx.auth_b["revision"],
        window_id=window["window_id"],
        status="effective_at_W2_under_published_amendment_policy",
        effective_from=window["opens_at"],
        effective_to=None,
        authorization_id=ctx.auth_b["authorization_id"],
        composition=copy.deepcopy(ctx.auth_b["approved_lines"]),
        approved_total=ctx.auth_b["approved_total"],
        round_budget_cap=ctx.auth_b.get("round_budget_cap", ctx.bundle.round["budget_cap"]),
        consent_basis=copy.deepcopy(ctx.auth_b["consent_basis"]),
        ballot_evidence=[ballot_ref(ctx.ballot_map_b[bid]) for bid in matched_ids],
        source_evidence=copy.deepcopy(ctx.source_evidence),
        validity_rule="公示条件边界修正延续 + 验签补签；证书同时绑定严格重计不足与实际沿用票，不借用 rev-1 直签票。",
        correction=correction,
        amendment_basis=copy.deepcopy(ctx.auth_b.get("amendment_basis", {})),
        tally_override=strict_override,
    )


def _initial_registrations(case: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        s["successor_id"]: registration_record(s, version=s.get("roster_version", "ROSTER-V1"),
                                                at=case["shift"]["roster_received_at"])
        for s in case["successors"]
        if s.get("registration_id")
    }


def _accepted_entry(cert: dict[str, Any], page_record: dict[str, Any], entry_no: int) -> dict[str, Any]:
    return {
        "entry_no": entry_no,
        "agenda_order": cert["agenda_order"],
        "agenda_id": cert["agenda_id"],
        "case_id": cert["case_id"],
        "certificate_id": cert["certificate_id"],
        "certificate_hash": cert["certificate_hash"],
        "page_id": page_record["page_id"],
        "page_path": page_record["html_path"],
        "successor_id": cert["named_successor"]["successor_id"],
        "successor_name": cert["named_successor"]["name"],
        "window_id": cert["window"]["window_id"],
        "decision": f"{cert['decision']['proposal_no']}@{cert['decision']['revision']}",
        "decision_digest": cert["decision"]["decision_digest"],
    }


# ---------------------------------------------------------------------------
# Pilot: one unchanged current decision + key-vote/registry mutations
# ---------------------------------------------------------------------------

def run_current_term_pilot(
    data_dir: str | Path = DEFAULT_DATA_DIR,
    out_dir: str | Path = DEFAULT_OUT_DIR / "handover" / "pilot",
    *,
    case: dict[str, Any] | None = None,
    context: SimpleNamespace | None = None,
) -> dict[str, Any]:
    data_dir = Path(data_dir)
    out_dir = Path(out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    case = case or load_handover_case(data_dir)
    ctx = context or build_shift_context(data_dir, out_dir / "source_evidence")

    agenda = find_agenda(case, "AG-01")
    successor_def = find_successor(case, agenda["successor_id"])
    window = find_window(case, agenda["window_id"])
    registrations = _initial_registrations(case)
    reg = registrations[successor_def["successor_id"]]
    successor = successor_snapshot(successor_def, reg)
    attachments = collect_attachments(agenda, ctx.repo_root)
    decision_a = build_decision_a(case, ctx)

    cert = issue_certificate(
        case=case, agenda=agenda, decision=decision_a, successor=successor, window=window,
        attachments=attachments, issued_at=window["issued_at"],
        certificate_id="HC-PILOT-P-LNW-REV1-NAMED",
    )
    book = HandoverBook(out_dir / "book")
    book.save_case(case)
    book.add_certificate(cert)
    instrument_id = "GAZETTE-PILOT-CURRENT-ISSUE-01"
    page = book.write_certificate_page(
        cert, instrument_id=instrument_id, entry_no=1, page_id="PAGE-PILOT-AG01-REV1"
    )
    instrument = {
        "instrument_id": instrument_id,
        "instrument_title": "本届单一未更改决定·试办生效文书（第 01 期）",
        "shift_id": case["shift"]["shift_id"],
        "issued_at": window["issued_at"],
        "entries": [_accepted_entry(cert, page, 1)],
        "entry_root": sha256_obj([_accepted_entry(cert, page, 1)]),
        "status": "issued",
    }
    book.save_instrument(instrument)

    registrations_path = out_dir / "successor_registrations.json"
    dump_json(registrations_path, list(registrations.values()))
    cert_verify_initial = verify_certificate(
        cert, case["keys"]["notary_hmac_key"], repo_root=ctx.repo_root,
        seal_key_by_ref=case["keys"],
    )
    page_hash_before = page["page_hash"]
    cert_file_hash_before = hash_file(book.certificates_path)
    page_file_hash_before = hash_file(book.root / page["html_path"])

    # Mutation 1: source ledger loses exactly one pivotal consent, V11.
    minus_ballots = [b for b in ctx.bundle.ballots if b["ballot_id"] != "V11"]
    eval_minus = evaluate_round(
        minus_ballots, ctx.bundle.proposals, ctx.bundle.round,
        ballot_key=ctx.bundle.ballot_key, verify_sigs=True,
        threshold_override=ctx.base_eval["majority_threshold"],
        threshold_basis="same_sealed_round_threshold_fixed_at_11_of_20",
    )
    tally_minus = next(t for t in eval_minus["tallies"] if t["proposal_id"] == "P-LNW")
    cert_verify_after_vote_loss = verify_certificate(
        cert, case["keys"]["notary_hmac_key"], repo_root=ctx.repo_root, seal_key_by_ref=case["keys"]
    )
    page_hash_after_vote_loss = sha256_text((book.root / page["html_path"]).read_text(encoding="utf-8"))

    # Restore the source consent and recompute the same stable binding.
    eval_restored = evaluate_round(
        ctx.bundle.ballots, ctx.bundle.proposals, ctx.bundle.round,
        ballot_key=ctx.bundle.ballot_key, verify_sigs=True,
    )
    auth_restored = authorization_for_proposal(eval_restored, "P-LNW", "rev-1")
    restored_ctx = copy.copy(ctx)
    restored_ctx.auth_a = auth_restored
    restored_ctx.base_eval = eval_restored
    decision_restored = build_decision_a(case, restored_ctx)

    # Mutation 2: change exactly one successor registration (LIN), not the cert.
    regs_v2 = copy.deepcopy(list(registrations.values()))
    changed_id = successor_def["successor_id"]
    changed = next(r for r in regs_v2 if r["successor_id"] == changed_id)
    old_reg_digest = changed["registration_digest"]
    changed.update({
        "roster_version": "ROSTER-V2-LIN-ONLY",
        "contact": "lin-yan.updated@handover-secretariat.invalid",
        "office": "秘书处交班室 1 号窗（登记更正）",
        "updated_at": REGISTRY_AMENDED_AT,
    })
    changed["registration_digest"] = sha256_obj({k: v for k, v in changed.items() if k != "registration_digest"})
    dump_json(registrations_path, regs_v2)
    book.append_event(
        "successor_registration_amended",
        {
            "successor_id": changed_id,
            "registration_id": changed["registration_id"],
            "changed_fields": ["roster_version", "contact", "office", "updated_at", "registration_digest"],
            "old_registration_digest": old_reg_digest,
            "new_registration_digest": changed["registration_digest"],
            "only_one_registration_changed": True,
        },
    )
    cert_verify_after_registry_change = verify_certificate(
        cert, case["keys"]["notary_hmac_key"], repo_root=ctx.repo_root, seal_key_by_ref=case["keys"]
    )
    page_hash_after_registry_change = sha256_text((book.root / page["html_path"]).read_text(encoding="utf-8"))
    cert_file_hash_after = hash_file(book.certificates_path)
    book_verify = book.verify_book(case, repo_root=ctx.repo_root)

    initial_by_id = {r["successor_id"]: r for r in registrations.values()}
    current_by_id = {r["successor_id"]: r for r in regs_v2}
    changed_rows = []
    for sid, old in initial_by_id.items():
        new = current_by_id[sid]
        diffs = {k: (old.get(k), new.get(k)) for k in set(old) | set(new) if old.get(k) != new.get(k)}
        if diffs:
            changed_rows.append({"successor_id": sid, "diffs": diffs})

    checks = [
        {"name": "pilot_initial_certificate_verifies", "ok": cert_verify_initial["ok"],
         "detail": cert_verify_initial["problems"]},
        {"name": "minus_V11_count_is_10_and_no_authorization",
         "ok": tally_minus["count"] == 10 and eval_minus["authorizations"] == [],
         "detail": {"count": tally_minus["count"], "authorizations": eval_minus["authorized_proposal_keys"]}},
        {"name": "original_certificate_survives_source_vote_loss",
         "ok": cert_verify_after_vote_loss["ok"] and cert_verify_after_vote_loss["checks"]["decision_digest_ok"],
         "detail": cert_verify_after_vote_loss["problems"]},
        {"name": "ledger_page_unchanged_by_source_mutation",
         "ok": page_hash_before == page_hash_after_vote_loss == page_hash_after_registry_change,
         "detail": {"before": page_hash_before, "after_vote_loss": page_hash_after_vote_loss,
                    "after_registry": page_hash_after_registry_change}},
        {"name": "restored_key_consent_recovers_same_decision_digest",
         "ok": decision_restored["decision_digest"] == decision_a["decision_digest"],
         "detail": {"original": decision_a["decision_digest"], "restored": decision_restored["decision_digest"]}},
        {"name": "exactly_one_successor_registration_changed",
         "ok": len(changed_rows) == 1 and changed_rows[0]["successor_id"] == changed_id,
         "detail": changed_rows},
        {"name": "original_certificate_still_verifies_after_registry_edit",
         "ok": cert_verify_after_registry_change["ok"],
         "detail": cert_verify_after_registry_change["problems"]},
        {"name": "certificate_file_unchanged_after_registry_edit",
         "ok": cert_file_hash_before == cert_file_hash_after,
         "detail": {"before": cert_file_hash_before, "after": cert_file_hash_after}},
        {"name": "pilot_book_chain_and_pages_verify", "ok": book_verify["ok"], "detail": book_verify},
    ]
    mutation_report = {
        "pilot": "current_single_unchanged_P-LNW_rev1",
        "certificate_id": cert["certificate_id"],
        "certificate_path": str(book.certificates_path),
        "page_path": str(book.root / page["html_path"]),
        "registrations_path": str(registrations_path),
        "source_mutation": {
            "withdrawn_ballot_id": "V11",
            "threshold_fixed": 11,
            "minus_count": tally_minus["count"],
            "minus_authorized_keys": eval_minus["authorized_proposal_keys"],
            "restored_support_count": ctx.base_eval["authorizations"][0]["consent_basis"]["support_count"],
            "decision_digest_unchanged_after_restore": decision_restored["decision_digest"] == decision_a["decision_digest"],
        },
        "registry_mutation": {"changed_successor_id": changed_id, "changed_rows": changed_rows},
        "certificate_verification": {
            "initial": cert_verify_initial,
            "after_vote_loss": cert_verify_after_vote_loss,
            "after_registry_change": cert_verify_after_registry_change,
        },
        "page_and_file_hashes": {
            "page_hash": page_hash_before,
            "page_file_sha256_after_all_mutations": page_file_hash_before,
            "certificates_json_sha256_before": cert_file_hash_before,
            "certificates_json_sha256_after": cert_file_hash_after,
        },
        "book_verification": book_verify,
        "checks": checks,
        "all_checks_passed": all(c["ok"] for c in checks),
    }
    dump_json(out_dir / "pilot_mutation_checks.json", mutation_report)
    dump_json(out_dir / "pilot_report.json", mutation_report)
    return mutation_report


# ---------------------------------------------------------------------------
# Final two-window shift with selectable seal authorization
# ---------------------------------------------------------------------------

def run_handover_shift(
    data_dir: str | Path = DEFAULT_DATA_DIR,
    out_dir: str | Path = DEFAULT_OUT_DIR / "handover" / "shift_whole",
    *,
    mode: str = "whole",
    case: dict[str, Any] | None = None,
    context: SimpleNamespace | None = None,
    repo_root: str | Path | None = None,
) -> dict[str, Any]:
    if mode not in ("whole", "item"):
        raise HandoverError(f"unknown seal mode {mode!r}; expected 'whole' or 'item'")
    data_dir = Path(data_dir)
    out_dir = Path(out_dir)
    book_dir = out_dir / "book"
    if book_dir.exists():
        shutil.rmtree(book_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    case = case or load_handover_case(data_dir)
    ctx = context or build_shift_context(data_dir, out_dir / "source_evidence")
    repo_root = Path(repo_root or ctx.repo_root)
    book = HandoverBook(book_dir)
    book.save_case(case)

    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: Any = "") -> bool:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})
        return bool(ok)

    # ---- W1: 甲 gets the already-fixed rev-1 decision --------------------
    agenda_a = find_agenda(case, "AG-01")
    succ_def_a = find_successor(case, agenda_a["successor_id"])
    window_a = find_window(case, agenda_a["window_id"])
    regs = _initial_registrations(case)
    succ_a = successor_snapshot(succ_def_a, regs[succ_def_a["successor_id"]])
    att_a = collect_attachments(agenda_a, repo_root)
    decision_a = build_decision_a(case, ctx)
    cert_a = issue_certificate(
        case=case, agenda=agenda_a, decision=decision_a, successor=succ_a, window=window_a,
        attachments=att_a, issued_at=window_a["issued_at"],
    )
    verify_a = verify_certificate(cert_a, case["keys"]["notary_hmac_key"], repo_root=repo_root,
                                  seal_key_by_ref=case["keys"])
    check("A_certificate_signature_and_binding_valid", verify_a["ok"], verify_a["problems"])
    book.add_certificate(cert_a)

    # ---- W2: 乙 gets the corrected rev-2 decision with correction chain ---
    agenda_b = find_agenda(case, "AG-02")
    succ_def_b = find_successor(case, agenda_b["successor_id"])
    window_b = find_window(case, agenda_b["window_id"])
    succ_b = successor_snapshot(succ_def_b, regs[succ_def_b["successor_id"]])
    att_b = collect_attachments(agenda_b, repo_root)
    decision_b = build_decision_b(case, ctx, decision_a, cert_a)
    chain_node_a = {
        "certificate_id": cert_a["certificate_id"],
        "certificate_hash": cert_a["certificate_hash"],
        "decision_id": decision_a["decision_id"],
        "proposal_no": decision_a["proposal_no"],
        "revision": decision_a["revision"],
        "successor_id": succ_a["successor_id"],
        "window_id": window_a["window_id"],
        "verification_ok": verify_a["ok"],
    }
    cert_b = issue_certificate(
        case=case, agenda=agenda_b, decision=decision_b, successor=succ_b, window=window_b,
        attachments=att_b, issued_at=window_b["issued_at"], correction_chain=[chain_node_a],
    )
    verify_b = verify_certificate(cert_b, case["keys"]["notary_hmac_key"], repo_root=repo_root,
                                  seal_key_by_ref=case["keys"])
    check("B_certificate_signature_binding_and_attachments_valid", verify_b["ok"], verify_b["problems"])
    check("B_correction_points_to_A_rev1",
          decision_b["correction"]["predecessor_certificate_id"] == cert_a["certificate_id"]
          and decision_b["correction"]["carried_ballot_ids"] == ["V08", "V09", "V10", "V11"],
          decision_b["correction"])
    check("B_does_not_inherit_direct_rev1_votes",
          decision_b["correction"]["direct_pinned_not_transferable"] == ["V01", "V02", "V03", "V04", "V05", "V06", "V07"],
          decision_b["correction"]["direct_pinned_not_transferable"])
    book.add_certificate(cert_b)

    oral_claims = case.get("oral_claims_not_consent", [])
    bound_ballot_ids = {
        ref["ballot_id"]
        for cert in (cert_a, cert_b)
        for ref in cert["decision"]["ballot_evidence"]
    }
    oral_guard_ok = (
        bool(oral_claims)
        and all(claim.get("disposition") == "REJECTED_AS_CONSENT" for claim in oral_claims)
        and not ({claim.get("claim_id") for claim in oral_claims} & bound_ballot_ids)
    )
    check(
        "same_title_or_oral_endorsement_cannot_borrow_prior_consent",
        oral_guard_ok,
        {"oral_claims": oral_claims, "bound_ballot_ids": sorted(bound_ballot_ids)},
    )

    certs_by_agenda = {"AG-01": cert_a, "AG-02": cert_b}

    # ---- Authorization-specific handover seals ---------------------------
    seal_attempts: list[dict[str, Any]] = []
    if mode == "item":
        for agenda in (agenda_a, agenda_b):
            cert = certs_by_agenda[agenda["agenda_id"]]
            seal = next(s for s in case["seals"] if s["seal_kind"] == "item" and agenda["agenda_id"] in s.get("agenda_ids", []))
            window = find_window(case, agenda["window_id"])
            endorsement = make_seal_endorsement(
                seal, cert, window_id=window["window_id"], issued_at=window["issued_at"],
                seal_key=case["keys"][seal["key_ref"]],
            )
            book.add_endorsement(cert, endorsement)
            seal_attempts.append({"agenda_id": agenda["agenda_id"], "seal_id": seal["seal_id"],
                                  "holder_id": seal["holder_id"], "window_id": window["window_id"],
                                  "ok": True})
            check(f"item_seal_{seal['seal_id']}_endorsement_valid",
                  verify_certificate(cert, case["keys"]["notary_hmac_key"], repo_root=repo_root,
                                     seal_key_by_ref=case["keys"])["ok"],
                  "endorsement verification failed")
    else:
        # Prove the whole seal's one-window restriction before the real W2 use.
        whole_seal = find_seal(case, "SEAL-WHOLE-HANDOVER")
        wrong_window_guard = {"attempted_window_id": window_a["window_id"], "allowed_window_id": whole_seal["available_window_id"]}
        try:
            probe_volume = {"volume_id": "PROBE", "shift_id": case["shift"]["shift_id"], "volume_root": "probe"}
            seal_volume(probe_volume, whole_seal, window_id=window_a["window_id"],
                        issued_at=window_a["issued_at"], seal_key=case["keys"][whole_seal["key_ref"]])
            wrong_window_guard["rejected"] = False
            check("whole_seal_rejects_W1_use", False, "W1 use was incorrectly accepted")
        except HandoverError as exc:
            wrong_window_guard["rejected"] = True
            wrong_window_guard["error"] = str(exc)
            check("whole_seal_rejects_W1_use", True, str(exc))
        seal_attempts.append({"seal_id": whole_seal["seal_id"], "window_guard": wrong_window_guard})

    # ---- One effective instrument issue and real pages -------------------
    instrument_id = case["shift"]["instrument_id"]
    entries: list[dict[str, Any]] = []
    page_records: dict[str, dict[str, Any]] = {}
    for entry_no, agenda in enumerate((agenda_a, agenda_b), start=1):
        cert = book.certificates[[c["certificate_id"] for c in book.certificates].index(certs_by_agenda[agenda["agenda_id"]]["certificate_id"])]
        page_id = f"PAGE-{agenda['agenda_id']}-{cert['decision']['revision'].upper()}"
        page = book.write_certificate_page(
            cert, instrument_id=instrument_id, entry_no=entry_no, page_id=page_id
        )
        page_records[agenda["agenda_id"]] = page
        entries.append(_accepted_entry(cert, page, entry_no))
    instrument = {
        "instrument_id": instrument_id,
        "instrument_title": "交班生效文书·第 2026-12-06 期（甲乙分开领取）",
        "shift_id": case["shift"]["shift_id"],
        "issued_at": VOLUME_COMPILED_AT,
        "entries": entries,
        "entry_root": sha256_obj(entries),
        "status": "issued",
    }
    book.save_instrument(instrument)

    # ---- Complete volume and council publication eligibility --------------
    volume_id = case["shift"]["volume_id"]
    volume = {
        "volume_id": volume_id,
        "shift_id": case["shift"]["shift_id"],
        "issued_at": VOLUME_COMPILED_AT,
        "authorization_mode": mode,
        "entries": [
            {
                "entry_no": e["entry_no"], "agenda_order": e["agenda_order"], "agenda_id": e["agenda_id"],
                "case_id": e["case_id"], "certificate_id": e["certificate_id"],
                "certificate_hash": e["certificate_hash"], "page_id": e["page_id"],
                "successor_id": e["successor_id"], "successor_name": e["successor_name"],
                "window_id": next(a["window_id"] for a in case["agenda"] if a["agenda_id"] == e["agenda_id"]),
            }
            for e in entries
        ],
    }
    volume["volume_root"] = sha256_obj({k: v for k, v in volume.items() if k != "volume_root"})

    publication_error: str | None = None
    whole_seal_record: dict[str, Any] | None = None
    if mode == "whole":
        whole_seal = find_seal(case, "SEAL-WHOLE-HANDOVER")
        whole_seal_record = seal_volume(
            volume, whole_seal, window_id=window_b["window_id"], issued_at=VOLUME_COMPILED_AT,
            seal_key=case["keys"][whole_seal["key_ref"]],
        )
        check("whole_volume_seal_applied_only_in_W2", bool(volume.get("whole_volume_seal")), whole_seal_record)
    else:
        item_w2 = next(s for s in case["seals"] if s["seal_kind"] == "item" and "AG-02" in s.get("agenda_ids", []))
        try:
            seal_volume(volume, item_w2, window_id=window_b["window_id"], issued_at=window_b["issued_at"],
                        seal_key=case["keys"][item_w2["key_ref"]])
            publication_error = "item seal was incorrectly accepted as whole-volume seal"
            check("item_seal_cannot_seal_complete_volume", False, publication_error)
        except HandoverError as exc:
            publication_error = str(exc)
            check("item_seal_cannot_seal_complete_volume", True, publication_error)

    volume_page = book.write_volume(volume)

    pending = [
        {
            "agenda_order": item["agenda_order"], "agenda_id": item["agenda_id"], "case_id": item.get("case_id"),
            "title": item["title"], "proposal_no": item.get("proposal_no"), "revision": item.get("revision"),
            "window_id": item.get("window_id"),
            "reason_codes": item.get("pending_reason_codes", ["NO_NAMED_CERTIFICATE"]),
            "reason": item.get("pending_reason", "no valid certificate"),
        }
        for item in case["agenda"]
        if item["agenda_id"] not in certs_by_agenda
    ]
    publishable = mode == "whole" and bool(volume.get("whole_volume_seal"))
    notice = {
        "notice_id": f"NOTICE-COUNCIL-{case['shift']['shift_id']}",
        "issued_at": VOLUME_COMPILED_AT,
        "shift_id": case["shift"]["shift_id"],
        "volume_id": volume_id,
        "volume_root": volume["volume_root"],
        "volume_page": volume_page["html_path"],
        "authorization_mode": mode,
        "accepted": [
            {
                **{k: e[k] for k in ("agenda_order", "agenda_id", "case_id", "certificate_id",
                                     "successor_id", "successor_name", "window_id", "page_path")},
                "proposal_no": next(c["decision"]["proposal_no"] for c in (cert_a, cert_b) if c["agenda_id"] == e["agenda_id"]),
                "revision": next(c["decision"]["revision"] for c in (cert_a, cert_b) if c["agenda_id"] == e["agenda_id"]),
            }
            for e in entries
        ],
        "pending": pending,
        "whole_volume_seal": volume.get("whole_volume_seal"),
        "publication_accepted_by_council": publishable,
        "publication_decision": (
            "ACCEPTED [WHOLE_VOLUME_SEAL]: whole-volume handover seal verifies complete volume" if publishable
            else "REJECTED [WHOLE_VOLUME_SEAL_REQUIRED]: council complete handover publication requires the "
                 "whole-volume seal; separate item seals prove only their own entries"
        ),
        "reason_codes": [] if publishable else ["WHOLE_VOLUME_SEAL_REQUIRED"],
    }
    book.write_notice(notice)
    book_status = book.status_report()
    book_verify = book.verify_book(case, repo_root=repo_root)
    check("book_chain_certificates_pages_and_seals_verify", book_verify["ok"], book_verify.get("problems") or book_verify)
    check("council_publication_eligibility_matches_seal_regime",
          notice["publication_accepted_by_council"] == (mode == "whole"),
          {"mode": mode, "publishable": publishable, "error": publication_error})

    report = {
        "shift_id": case["shift"]["shift_id"],
        "seal_mode": mode,
        "book_dir": str(book_dir),
        "report_path": str(out_dir / "shift_report.json"),
        "recipients": [
            {
                "agenda_id": a["agenda_id"], "case_id": a["case_id"],
                "certificate_id": certs_by_agenda[a["agenda_id"]]["certificate_id"],
                "proposal": f"{certs_by_agenda[a['agenda_id']]['decision']['proposal_no']}@"
                            f"{certs_by_agenda[a['agenda_id']]['decision']['revision']}",
                "successor_id": a["successor_id"],
                "successor_name": succ_def_a["name"] if a["agenda_id"] == "AG-01" else succ_def_b["name"],
                "window_id": a["window_id"],
                "page": page_records[a["agenda_id"]]["html_path"],
                "certificate_hash": certs_by_agenda[a["agenda_id"]]["certificate_hash"],
            }
            for a in (agenda_a, agenda_b)
        ],
        "correction_lineage": {
            "A": {"certificate_id": cert_a["certificate_id"], "decision": f"{decision_a['proposal_no']}@{decision_a['revision']}",
                  "support_ballot_ids": decision_a["consent_basis"]["support_ballot_ids"]},
            "B": {"certificate_id": cert_b["certificate_id"], "decision": f"{decision_b['proposal_no']}@{decision_b['revision']}",
                  "matched_ballot_ids": [b["ballot_id"] for b in decision_b["ballot_evidence"]],
                  "carried_ballot_ids": decision_b["correction"]["carried_ballot_ids"],
                  "not_transferable_direct": decision_b["correction"]["direct_pinned_not_transferable"]},
        },
        "instrument_id": instrument_id,
        "volume": {"volume_id": volume_id, "volume_root": volume["volume_root"],
                   "whole_volume_sealed": bool(volume.get("whole_volume_seal")),
                   "page": volume_page["html_path"]},
        "council_notice": {"path": str(book.notice_path), "html": str(book.root / "council_complete_handover_notice.html"),
                           "publishable": publishable, "decision": notice["publication_decision"]},
        "pending": pending,
        "seal_attempts": seal_attempts,
        "publication_error": publication_error,
        "book_status": book_status,
        "book_verification": book_verify,
        "checks": checks,
        "all_checks_passed": all(c["ok"] for c in checks),
    }
    dump_json(out_dir / "shift_report.json", report)
    return report


# ---------------------------------------------------------------------------
# Top-level reproducible demo
# ---------------------------------------------------------------------------

def write_markdown_summary(report: dict[str, Any], path: str | Path) -> None:
    lines = [
        "# 交班公证台演练报告",
        "",
        f"- 班次：`{report['shift_id']}`",
        f"- 总判定：**{'ALL PASS' if report['all_checks_passed'] else 'HAS FAILURES'}**",
        f"- Git 工作树：`{report['git_worktree']['path']}` @ `{report['git_worktree']['head'][:12]}`",
        "",
        "## 随仓小测",
        "",
        "| 检查 | 结果 | 输出 |",
        "|---|---:|---|",
    ]
    semantic_check_names = {
        "baseline_checks/vote.py": "整轮计票：唯一 P-LNW@rev-1 授权与组成行",
        "baseline_checks/rev.py": "续票修订：V08–V11 实际沿用并叠加 V21",
    }
    for name, check in report["bundled_checks"].items():
        out = (check.get("stdout") or check.get("output", {}).get("stdout", "")).replace("\n", " ")
        label = f"{semantic_check_names.get(name, name)} `{name}`"
        lines.append(f"| {label} | {'PASS' if check['ok'] else 'FAIL'} | {out[:180]} |")
    lines.extend(["", "## 本届单一决定突变试办", "",
                  f"- 证书：`{report['pilot']['certificate_id']}`",
                  f"- 撤 V11：{report['pilot']['source_mutation']['minus_count']}/11，授权为空；原证书与册页仍验真。",
                  f"- 恢复 V11：决定摘要 digest 不变。",
                  f"- 登记变更：仅 {report['pilot']['registry_mutation']['changed_successor_id']} 一人；原证书文件哈希不变。",
                  ""])
    if report.get("correction_matrix"):
        cm = report["correction_matrix"]
        lines.extend([
            "## 同号议案更正矩阵（撤回 / 改版 / 重新签发）",
            "",
            f"- 矩阵总判定：**{'PASS' if cm['all_checks_passed'] else 'FAIL'}**；报告 `{cm['report']}`",
            f"- 证书链：{', '.join(cm['certificates'])}",
            "- 原始 M1–M3、改版 R1–R4、重签 N1–N4 分轮绑定，重签链可经撤回证书查回原始证书；口头主张未入票。",
            "",
        ])
    for mode_key, title in (("shift_whole", "实际授权：整册章秘书（W2 可用）"), ("shift_item", "对照授权：两轮逐条章")):
        r = report[mode_key]
        lines.extend([f"## {title}", "",
                      f"- 总检查：{'PASS' if r['all_checks_passed'] else 'FAIL'}",
                      f"- 完整交班公示：**{'可公示' if r['council_notice']['publishable'] else '不可公示'}** — {r['council_notice']['decision']}",
                      "",
                      "| 接收人 | 窗口 | 领到版本 | 证书 | 册页 |", "|---|---|---|---|---|"])
        for rec in r["recipients"]:
            lines.append(
                f"| {rec['successor_name']}（{rec['successor_id']}） | {rec['window_id']} | "
                f"`{rec['proposal']}` | `{rec['certificate_id']}` | `{rec['page']}` |"
            )
        lines.append("")
        if r["pending"]:
            lines.append("待接：")
            for p in r["pending"]:
                lines.append(f"- AG{p['agenda_order']} {p['agenda_id']}：{p['title']} / {', '.join(p['reason_codes'])}")
            lines.append("")
    lines.extend(["## 关键判定", "",
                  "1. 甲在 HW-W1 只领 `P-LNW@rev-1`，绑定 V01–V11 与原组成行。",
                  "2. 乙在 HW-W2 只领 `P-LNW@rev-2-AMEND`，绑定 V08–V11 实际沿用、V21 补签及变更后的 DRN-ALT 行；V01–V07 直签不转移。",
                  "3. 同名/同标题或口头补签不能借用前届同意；更正关系由证书链和 digest 查回。",
                  "4. 整册章仅在 HW-W2 可用，可封印完整整册并满足理事会公示；逐条章只能证明各自册页。",
                  ""])
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def run_handover_demo(
    data_dir: str | Path = DEFAULT_DATA_DIR,
    out_dir: str | Path = DEFAULT_OUT_DIR / "handover",
    *,
    modes: tuple[str, ...] = ("whole", "item"),
) -> dict[str, Any]:
    data_dir = Path(data_dir)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    repo_root = data_dir.resolve().parent
    case = load_handover_case(data_dir)

    # 1) Real Git worktree for the current tally + bundled revision/continuation checks.
    worktree_info = ensure_current_tally_worktree(repo_root)
    wt_checks = {
        "baseline_checks/rev.py": run_python_checks(worktree_info["worktree_path"], "baseline_checks/rev.py"),
        "baseline_checks/vote.py": run_python_checks(worktree_info["worktree_path"], "baseline_checks/vote.py"),
    }
    # Generate the current tally evaluation inside the worktree itself.
    tally_proc = subprocess_run_python_module(
        worktree_info["worktree_path"],
        ["-m", "renovote.cli", "authorize", "--out", "current_tally_evaluation.json"],
    )
    summary_md = [
        "# Current tally Git worktree snapshot",
        "",
        f"- worktree: `{worktree_info['worktree_path']}`",
        f"- branch: `{worktree_info.get('branch')}`",
        f"- HEAD: `{worktree_info['head']}`",
        f"- authorize rc: {tally_proc['returncode']}",
        "",
        "## baseline_checks/rev.py", f"```\n{wt_checks['baseline_checks/rev.py']['stdout']}\n```",
        "## baseline_checks/vote.py", f"```\n{wt_checks['baseline_checks/vote.py']['stdout']}\n```",
    ]
    (Path(worktree_info["worktree_path"]) / "CURRENT_TALLY_WORKTREE.md").write_text(
        "\n".join(summary_md), encoding="utf-8"
    )
    worktree_info["status_short_after_snapshot"] = run_git_status(worktree_info["worktree_path"])
    git_evidence = {
        "worktree": worktree_info,
        "tally_authorize": tally_proc,
        "bundled_checks_in_worktree": wt_checks,
        "snapshot_files": ["current_tally_evaluation.json", "CURRENT_TALLY_WORKTREE.md"],
    }
    dump_json(out_dir / "git_worktree_evidence.json", git_evidence)

    main_checks = {
        "baseline_checks/rev.py": run_python_checks(repo_root, "baseline_checks/rev.py"),
        "baseline_checks/vote.py": run_python_checks(repo_root, "baseline_checks/vote.py"),
    }

    # Shared expensive evidence context (baseline tally + late branch).
    context = build_shift_context(data_dir, out_dir / "source_evidence")
    pilot = run_current_term_pilot(data_dir, out_dir / "pilot", case=case, context=context)

    shift_results: dict[str, Any] = {}
    if "whole" in modes:
        shift_results["shift_whole"] = run_handover_shift(
            data_dir, out_dir / "shift_whole", mode="whole", case=case, context=context, repo_root=repo_root
        )
    if "item" in modes:
        shift_results["shift_item"] = run_handover_shift(
            data_dir, out_dir / "shift_item", mode="item", case=case, context=context, repo_root=repo_root
        )

    # Same-number revision/withdrawal/reissue matrix (synthetic but real tally/seals).
    from .lineage import run_correction_matrix
    lineage = run_correction_matrix(out_dir / "correction_matrix")

    all_checks = list(pilot["checks"])
    for r in shift_results.values():
        all_checks.extend(r["checks"])
    all_checks.extend(lineage["checks"])
    # Git/check gates are part of the top-level acceptance.
    git_gate = bool(tally_proc["returncode"] == 0 and all(c["ok"] for c in wt_checks.values())
                           and all(c["ok"] for c in main_checks.values()))
    all_checks.append({"name": "git_worktree_and_bundled_revision_checks_pass", "ok": git_gate,
                       "detail": git_evidence})

    report = {
        "schema": "renovote.handover_demo_report/v1",
        "shift_id": case["shift"]["shift_id"],
        "generated_at": now_iso(),
        "selected_authorization": "whole_volume_secretary" if "whole" in modes else "item_seals",
        "git_worktree": {
            "path": worktree_info["worktree_path"], "head": worktree_info["head"],
            "branch": worktree_info.get("branch"),
            "evidence": str(out_dir / "git_worktree_evidence.json"),
        },
        "bundled_checks": main_checks,
        "pilot": {
            "certificate_id": pilot["certificate_id"],
            "certificate_path": pilot["certificate_path"],
            "page_path": pilot["page_path"],
            "source_mutation": pilot["source_mutation"],
            "registry_mutation": pilot["registry_mutation"],
            "all_checks_passed": pilot["all_checks_passed"],
            "checks": pilot["checks"],
        },
        **shift_results,
        "correction_matrix": {
            "report": str(out_dir / "correction_matrix" / "correction_matrix_report.json"),
            "book_dir": lineage["book_dir"],
            "certificates": lineage["certificates"],
            "all_checks_passed": lineage["all_checks_passed"],
        },
        "checks": all_checks,
        "all_checks_passed": all(c["ok"] for c in all_checks),
        "artifacts": {
            "report_json": str(out_dir / "handover_report.json"),
            "report_markdown": str(out_dir / "handover_report.md"),
            "git_evidence": str(out_dir / "git_worktree_evidence.json"),
            "pilot_report": str(out_dir / "pilot" / "pilot_report.json"),
            "correction_matrix_report": str(out_dir / "correction_matrix" / "correction_matrix_report.json"),
            "whole_shift_report": str(out_dir / "shift_whole" / "shift_report.json") if "whole" in modes else None,
            "item_shift_report": str(out_dir / "shift_item" / "shift_report.json") if "item" in modes else None,
        },
    }
    dump_json(out_dir / "handover_report.json", report)
    write_markdown_summary(report, out_dir / "handover_report.md")
    return report


def subprocess_run_python_module(cwd: str | Path, argv: list[str]) -> dict[str, Any]:
    import subprocess

    proc = subprocess.run(["python3", *argv], cwd=str(cwd), text=True, capture_output=True, timeout=180)
    return {"argv": argv, "returncode": proc.returncode, "stdout": proc.stdout[-4000:], "stderr": proc.stderr[-4000:]}


def run_git_status(cwd: str | Path) -> str:
    import subprocess

    proc = subprocess.run(["git", "status", "--short"], cwd=str(cwd), text=True, capture_output=True)
    return proc.stdout
