"""Command line interface for the renovation package-authorization cabinet.

Examples
--------
python3 -m renovote.cli demo
python3 -m renovote.cli authorize
python3 -m renovote.cli query --proposal P-LNW --store out/store_main
python3 -m renovote.cli query --receipt RCPT-2026-0001 --store out/store_main
python3 -m renovote.cli verify-chain --store out/store_main
python3 -m renovote.cli late
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .demo import run_all
from .engine import evaluate_round
from .handover import HandoverBook, load_handover_case, run_handover_demo
from .late import load_imported_ballot, load_imported_work_record, run_late_branch
from .repository import DEFAULT_DATA_DIR, DEFAULT_OUT_DIR, DataBundle, dump_json, load_json
from .store import Store


def _print_json(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_demo(args: argparse.Namespace) -> int:
    report = run_all(args.data, args.out)
    return 0 if report["all_checks_passed"] else 1


def cmd_authorize(args: argparse.Namespace) -> int:
    bundle = DataBundle(args.data)
    ballots = bundle.ballots
    if args.ballots:
        ballots = load_json(args.ballots)["ballots"] if Path(args.ballots).suffix == ".json" else load_json(args.ballots)
    evaluation = evaluate_round(
        ballots, bundle.proposals, bundle.round,
        ballot_key=bundle.ballot_key, verify_sigs=not args.no_verify_sigs,
    )
    if args.out:
        dump_json(args.out, evaluation)
        print(f"written {args.out}")
    else:
        _print_json({
            "round_id": evaluation["round_id"],
            "valid_ballot_count": evaluation["valid_ballot_count"],
            "majority_threshold": evaluation["majority_threshold"],
            "tallies": [
                {"proposal_id": t["proposal_id"], "revision": t["revision"],
                 "count": t["count"], "threshold": t["threshold"], "passes": t["passes"],
                 "ballot_ids": t["ballot_ids"]}
                for t in evaluation["tallies"]
            ],
            "authorizations": [
                {"authorization_id": a["authorization_id"], "proposal_id": a["proposal_id"],
                 "revision": a["revision"], "approved_total": a["approved_total"],
                 "approved_lines": a["approved_lines"]}
                for a in evaluation["authorizations"]
            ],
        })
    return 0 if evaluation["authorizations"] else 2


def cmd_query(args: argparse.Namespace) -> int:
    store = Store(args.store).attach_keys(DataBundle(args.data).cabinet_key)
    if args.proposal:
        result = store.query_by_proposal(args.proposal)
    elif args.receipt:
        result = store.query_by_receipt(args.receipt)
    elif args.payee:
        result = store.query_by_payee(args.payee)
    else:
        print("one of --proposal/--receipt/--payee is required", file=sys.stderr)
        return 2
    _print_json(result)
    if args.receipt and result.get("found") and result.get("seal_verification", {}).get("ok") is False:
        return 1
    if args.receipt and not result.get("found"):
        return 3
    return 0


def cmd_verify_chain(args: argparse.Namespace) -> int:
    store = Store(args.store)
    ok, msg = store.verify_chain()
    _print_json({"store": str(store.root), "ok": ok, "message": msg,
                 "events": len(store.chain_events())})
    return 0 if ok else 1


def cmd_late(args: argparse.Namespace) -> int:
    report = run_late_branch(args.data, args.out)
    _print_json({k: v for k, v in report.items() if k not in ("before_import", "after_import")})
    return 0 if report["final_voucher"]["seal_ok"] and report["chain"]["ok"] else 1


def cmd_verify_ballots(args: argparse.Namespace) -> int:
    bundle = DataBundle(args.data)
    evaluation = evaluate_round(bundle.ballots, bundle.proposals, bundle.round,
                                ballot_key=bundle.ballot_key, verify_sigs=True)
    _print_json({"total": len(bundle.ballots),
                 "invalid": evaluation["withdrawn_or_invalid"]})
    return 0 if not evaluation["withdrawn_or_invalid"] else 1


def cmd_import_vote(args: argparse.Namespace) -> int:
    bundle = DataBundle(args.data)
    ballot = load_imported_ballot(args.file, bundle.ballot_key)  # verifies HMAC
    store = Store(args.store).attach_keys(bundle.cabinet_key)
    if not store.ballots:
        store.seed_from_bundle(bundle)
    if any(b["ballot_id"] == ballot["ballot_id"] for b in store.ballots):
        print(f"ballot {ballot['ballot_id']} already present in {args.store}", file=sys.stderr)
        return 2
    ballots = store.ballots + [ballot]
    store.ballots = ballots
    ev = store.append_event(
        "ballot_imported_cli",
        {"ballot_id": ballot["ballot_id"], "group_id": ballot.get("group_id"),
         "file": args.file, "consent_mode": ballot["consent"].get("mode")},
    )
    _print_json({"imported": True, "ballot_id": ballot["ballot_id"],
                 "consent_mode": ballot["consent"].get("mode"),
                 "store": str(store.root), "chain_event_seq": ev["seq"]})
    return 0


def cmd_import_acceptance(args: argparse.Namespace) -> int:
    bundle = DataBundle(args.data)
    record = load_imported_work_record(args.file)
    store = Store(args.store).attach_keys(bundle.cabinet_key)
    if not store.work_records:
        store.seed_from_bundle(bundle)
    records = [w for w in store.work_records if w["work_record_id"] != record["work_record_id"]]
    records.append(record)
    store.work_records = records
    ev = store.append_event(
        "acceptance_imported_cli",
        {"work_record_id": record["work_record_id"], "item_code": record["item_code"],
         "detail_id": record.get("detail_id"), "amount": record.get("amount"), "file": args.file},
    )
    _print_json({"imported": True, "work_record_id": record["work_record_id"],
                 "item_code": record["item_code"], "amount": record.get("amount"),
                 "store": str(store.root), "chain_event_seq": ev["seq"]})
    return 0


def cmd_handover_demo(args: argparse.Namespace) -> int:
    modes = ("whole", "item") if args.seal_mode == "both" else (args.seal_mode,)
    report = run_handover_demo(args.data, args.out, modes=modes)
    _print_json({
        "report": str(Path(args.out) / "handover_report.json"),
        "markdown": str(Path(args.out) / "handover_report.md"),
        "all_checks_passed": report["all_checks_passed"],
        "check_count": len(report["checks"]),
        "whole_publishable": report.get("shift_whole", {}).get("council_notice", {}).get("publishable"),
        "item_publishable": report.get("shift_item", {}).get("council_notice", {}).get("publishable"),
        "git_worktree": report["git_worktree"],
    })
    return 0 if report["all_checks_passed"] else 1


def cmd_handover_status(args: argparse.Namespace) -> int:
    status = HandoverBook(args.book).status_report()
    _print_json(status)
    return 0 if status["chain_ok"] else 1


def cmd_handover_verify(args: argparse.Namespace) -> int:
    case = load_handover_case(args.data)
    repo_root = Path(args.data).resolve().parent
    result = HandoverBook(args.book).verify_book(case, repo_root=repo_root)
    _print_json({"book": args.book, **result})
    return 0 if result["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="renovote", description="街坊修缮成套授权与付款柜复核")
    p.add_argument("--data", default=str(DEFAULT_DATA_DIR), help="数据目录（默认 data/）")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("demo", help="运行全部情景演练并写出 out/ 证据")
    sp.add_argument("--out", default=str(DEFAULT_OUT_DIR))
    sp.set_defaults(func=cmd_demo)

    sp = sub.add_parser("authorize", help="计票并生成成套授权")
    sp.add_argument("--ballots", default=None, help="可选：覆盖 ballots JSON（数组或 {ballots:[...]}）")
    sp.add_argument("--out", default=None, help="把完整评估写入 JSON 文件")
    sp.add_argument("--no-verify-sigs", action="store_true")
    sp.set_defaults(func=cmd_authorize)

    sp = sub.add_parser("query", help="重开后按提案号/收款号/收款方查询")
    sp.add_argument("--store", default=str(DEFAULT_OUT_DIR / "store_main"))
    sp.add_argument("--proposal", default=None)
    sp.add_argument("--receipt", default=None)
    sp.add_argument("--payee", default=None)
    sp.set_defaults(func=cmd_query)

    sp = sub.add_parser("verify-chain", help="校验存储哈希链")
    sp.add_argument("--store", default=str(DEFAULT_OUT_DIR / "store_main"))
    sp.set_defaults(func=cmd_verify_chain)

    sp = sub.add_parser("late", help="迟来替代：导入新投票+新验收并完成替代项付款")
    sp.add_argument("--out", default=str(DEFAULT_OUT_DIR))
    sp.set_defaults(func=cmd_late)

    sp = sub.add_parser("verify-ballots", help="校验二十张票的签名")
    sp.set_defaults(func=cmd_verify_ballots)

    sp = sub.add_parser("import-vote", help="导入一份可导入的新投票 JSON（验签后入链）")
    sp.add_argument("--file", required=True, help="如 data/import/new_vote.json")
    sp.add_argument("--store", default=str(DEFAULT_OUT_DIR / "store_imports"))
    sp.set_defaults(func=cmd_import_vote)

    sp = sub.add_parser("import-acceptance", help="导入一份可导入的新验收/现场工作量 JSON")
    sp.add_argument("--file", required=True, help="如 data/import/new_acceptance.json")
    sp.add_argument("--store", default=str(DEFAULT_OUT_DIR / "store_imports"))
    sp.set_defaults(func=cmd_import_acceptance)

    sp = sub.add_parser("handover-demo", help="两届/两轮具名交接证书、册页、突变与印章授权全演练")
    sp.add_argument("--out", default=str(DEFAULT_OUT_DIR / "handover"))
    sp.add_argument("--seal-mode", choices=["both", "whole", "item"], default="both",
                   help="实际签发授权：whole=整册章秘书；item=两轮逐条章；both=整册实办+逐条对照")
    sp.set_defaults(func=cmd_handover_demo)

    sp = sub.add_parser("handover-status", help="重开交接册账：查询已接/待接、整册与公示状态")
    sp.add_argument("--book", default=str(DEFAULT_OUT_DIR / "handover" / "shift_whole" / "book"))
    sp.set_defaults(func=cmd_handover_status)

    sp = sub.add_parser("handover-verify", help="校验交接册账链、证书封印、册页哈希与整册章")
    sp.add_argument("--book", default=str(DEFAULT_OUT_DIR / "handover" / "shift_whole" / "book"))
    sp.set_defaults(func=cmd_handover_verify)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
