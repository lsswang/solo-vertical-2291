#!/usr/bin/env python3
"""Regenerate the deterministic two-window handover case fixture.

The handover case deliberately reuses the sealed renovation chain in
``data/``: AG-01 is the unchanged P-LNW@rev-1 decision from the full-round
tally, and AG-02 is the P-LNW@rev-2 conditional-boundary correction already
audited by ``baseline_checks/vote.py`` and ``renovote.late``.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from renovote.repository import dump_json  # noqa: E402

HANDOVER_DIR = ROOT / "data" / "handover"
HANDOVER_DIR.mkdir(parents=True, exist_ok=True)

case = {
    "schema": "renovote.handover_case/v1",
    "description": (
        "连续两届/两轮交班窗口的具名证书、议程顺位、可附文件、接手人名录与印章授权；"
        "所有密钥均为随仓公开的虚构演练密钥。"
    ),
    "shift": {
        "shift_id": "HANDOVER-2026-12-06",
        "date": "2026-12-06",
        "notary_desk_id": "NOTARY-HANDOVER-2184",
        "term_id": "CC-LH-22",
        "roster_received_at": "2026-12-06T08:30:00+08:00",
        "instrument_id": "GAZETTE-HANDOVER-20261206-ISSUE-01",
        "volume_id": "VOL-HANDOVER-2026-12-06",
        "rules": [
            "Same proposal number/title is an index, never a consent transfer.",
            "Each certificate binds the exact revision, window, signed ballots and composition.",
            "Oral endorsements cannot supplement or borrow a prior term's consent.",
            "A complete council handover publication accepts only the whole-volume seal.",
        ],
    },
    "keys": {
        "notary_hmac_key": "fictional-handover-notary-key-2184",
        "whole_volume_seal_key": "fictional-whole-volume-seal-key-2184",
        "item_w1_seal_key": "fictional-item-w1-seal-key-2184",
        "item_w2_seal_key": "fictional-item-w2-seal-key-2184",
        "note": "虚构演练密钥，随数据公开，仅用于证书/印章防篡改复核。",
    },
    "windows": [
        {
            "window_id": "HW-W1",
            "label": "交班第一轮窗口（甲案·旧版已定）",
            "opens_at": "2026-12-06T09:00:00+08:00",
            "closes_at": "2026-12-06T12:00:00+08:00",
            "issued_at": "2026-12-06T10:30:00+08:00",
        },
        {
            "window_id": "HW-W2",
            "label": "交班第二轮窗口（乙案·修正版生效）",
            "opens_at": "2026-12-06T14:00:00+08:00",
            "closes_at": "2026-12-06T17:00:00+08:00",
            "issued_at": "2026-12-06T15:30:00+08:00",
        },
    ],
    "successors": [
        {
            "successor_id": "SCR-LIN-01",
            "name": "林砚",
            "role": "第一轮当班接手人；甲案 P-LNW@rev-1 具名接收人",
            "term_id": "CC-LH-22",
            "window_ids": ["HW-W1"],
            "registration_id": "REG-LIN-01",
            "roster_version": "ROSTER-V1",
            "contact": "lin-yan@secretariat-fic.invalid",
            "office": "秘书处交班室 1 号窗",
            "attendance_note": "只来第一轮窗口，不参加第二轮领取。",
        },
        {
            "successor_id": "SCR-SHEN-02",
            "name": "沈续",
            "role": "第二轮当班接手人；乙案 P-LNW@rev-2 修正卷具名接收人",
            "term_id": "CC-LH-22",
            "window_ids": ["HW-W2"],
            "registration_id": "REG-SHEN-02",
            "roster_version": "ROSTER-V1",
            "contact": "shen-xu@secretariat-fic.invalid",
            "office": "秘书处交班室 2 号窗",
            "attendance_note": "只来第二轮窗口，只接收修正版而非旧 rev-1。",
        },
        {
            "successor_id": "SCR-GU-SECRETARY",
            "name": "顾全",
            "role": "会务组秘书；受聘持有整册交班章",
            "term_id": "CC-LH-22",
            "window_ids": ["HW-W2"],
            "registration_id": "REG-GU-01",
            "roster_version": "ROSTER-V1",
            "contact": "gu-quan@affairs-fic.invalid",
            "office": "会务组公证台",
            "attendance_note": "整册章整个班次仅授权在 HW-W2 使用一次完整封印。",
        },
    ],
    "seals": [
        {
            "seal_id": "SEAL-WHOLE-HANDOVER",
            "seal_text": "整册交班章",
            "seal_kind": "whole_volume",
            "holder_id": "SCR-GU-SECRETARY",
            "available_window_id": "HW-W2",
            "key_ref": "whole_volume_seal_key",
            "scope": "complete_volume",
            "description": "一名秘书持有的整册章；整个班次只在第二轮窗口可用；只有它能证明整册完整性并满足理事会完整交班公示。",
        },
        {
            "seal_id": "SEAL-ITEM-W1",
            "seal_text": "第一轮逐条章",
            "seal_kind": "item",
            "holder_id": "SCR-LIN-01",
            "window_id": "HW-W1",
            "agenda_ids": ["AG-01"],
            "key_ref": "item_w1_seal_key",
            "scope": "agenda_certificate_page",
            "description": "分派给第一轮当班接手人，只能背书 AG-01 册页。",
        },
        {
            "seal_id": "SEAL-ITEM-W2",
            "seal_text": "第二轮逐条章",
            "seal_kind": "item",
            "holder_id": "SCR-SHEN-02",
            "window_id": "HW-W2",
            "agenda_ids": ["AG-02"],
            "key_ref": "item_w2_seal_key",
            "scope": "agenda_certificate_page",
            "description": "分派给第二轮当班接手人，只能背书 AG-02 册页；不能证明整册完整性。",
        },
    ],
    "agenda": [
        {
            "agenda_order": 1,
            "agenda_id": "AG-01",
            "case_id": "JIA-PLNW-REV1",
            "title": "甲：P-LNW 同名议案 rev-1 授权第一轮已确定，林砚只来第一轮",
            "proposal_no": "P-LNW",
            "revision": "rev-1",
            "window_id": "HW-W1",
            "successor_id": "SCR-LIN-01",
            "term_id": "CC-LH-22",
            "allowed_attachment_kinds": [
                "round_rule", "proposal_revision", "ballot_ledger", "whole_round_check"
            ],
            "attachments": [
                {"kind": "round_rule", "path": "data/round.json", "label": "当轮规则、固定门槛与修正政策"},
                {"kind": "proposal_revision", "path": "data/proposals.json", "label": "P-LNW@rev-1 公布组成行"},
                {"kind": "ballot_ledger", "path": "data/ballots.json", "label": "二十张签名票台账"},
                {"kind": "whole_round_check", "path": "baseline_checks/vote.py",
                 "label": "随仓整轮小测 vote.py：唯一授权修订与 DRN/NLT/WAL 组成行"},
            ],
        },
        {
            "agenda_order": 2,
            "agenda_id": "AG-02",
            "case_id": "YI-PLNW-REV2",
            "title": "乙：P-LNW 旧 rev-1 到第二轮失效，rev-2 修正版第二轮生效，沈续只来第二轮",
            "proposal_no": "P-LNW",
            "revision": "rev-2",
            "window_id": "HW-W2",
            "successor_id": "SCR-SHEN-02",
            "term_id": "CC-LH-22",
            "allowed_attachment_kinds": [
                "round_rule", "proposal_revision", "revision_request", "supplementary_ballot",
                "acceptance_record", "continuation_check", "ballot_ledger"
            ],
            "attachments": [
                {"kind": "round_rule", "path": "data/round.json", "label": "PRE-6 与 conditional_boundary 修正政策"},
                {"kind": "proposal_revision", "path": "data/proposals.json", "label": "旧 rev-1 组成行对照"},
                {"kind": "revision_request", "path": "data/late_alternative.json", "label": "封票后 P-LNW@rev-2 替代明细"},
                {"kind": "supplementary_ballot", "path": "data/import/new_vote.json", "label": "V21 验签补签票"},
                {"kind": "acceptance_record", "path": "data/import/new_acceptance.json", "label": "DRN-ALT 合格验收"},
                {"kind": "continuation_check", "path": "baseline_checks/rev.py",
                 "label": "随仓续票/修订小测 rev.py：实际沿用 V08–V11 + V21"},
                {"kind": "ballot_ledger", "path": "data/ballots.json", "label": "原始二十张票与直签/条件票类型"},
            ],
        },
        {
            "agenda_order": 3,
            "agenda_id": "AG-03",
            "case_id": "PENDING-P-PAV",
            "title": "待接：P-PAV 路面修补虽有合格验收，但整轮仅 2/11，无真实授权证书",
            "proposal_no": "P-PAV",
            "revision": "rev-1",
            "window_id": "HW-W2",
            "successor_id": None,
            "term_id": "CC-LH-22",
            "allowed_attachment_kinds": ["ballot_ledger", "acceptance_record", "round_rule"],
            "attachments": [
                {"kind": "ballot_ledger", "path": "data/ballots.json", "label": "P-PAV 仅 V16、V20 两张同意"},
                {"kind": "acceptance_record", "path": "data/work_records.json", "label": "WR-PAV-01 合格验收（不能替代授权）"},
                {"kind": "round_rule", "path": "data/round.json", "label": "严格过半门槛 11"},
            ],
            "pending_reason_codes": ["NO_MAJORITY_AUTHORIZATION"],
            "pending_reason": "P-PAV 仅 2 张同意，低于固定门槛 11；验收合格不等于议案授权，故不发交接证书、不编入生效文书。",
        },
    ],
    "oral_claims_not_consent": [
        {
            "claim_id": "ORAL-TERM-HANDOVER-01",
            "speaker": "虚构前届委员（未署名票）",
            "claim": "看到 P-LNW 标题相同，口头说第二轮也算同意旧届意见。",
            "disposition": "REJECTED_AS_CONSENT",
            "reason": "没有当轮签名票、没有命中 rev-2 边界；同标题和口头补签均不得借用 V01–V11 或前届同意。",
        }
    ],
}

dump_json(HANDOVER_DIR / "handover_case.json", case)
print("handover case written:", HANDOVER_DIR / "handover_case.json")
print("agenda items:", len(case["agenda"]), "| successors:", len(case["successors"]), "| seals:", len(case["seals"]))
