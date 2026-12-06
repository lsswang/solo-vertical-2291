#!/usr/bin/env bash
# 一键复跑交班公证台：夹具 -> 随仓整轮/续票小测 -> 全量测试 ->
# Git 工作树与双窗口签发演练 -> 新进程重开校验。仅依赖 Python 标准库与 git。
# 用法：./run_handover.sh
set -u
cd "$(dirname "$0")"

mkdir -p out
LOG=out/handover_run.log
: > "$LOG"

run() {
  printf '\n$ %s\n' "$*" | tee -a "$LOG"
  "$@" 2>&1 | tee -a "$LOG"
  local rc=${PIPESTATUS[0]}
  if [ "$rc" -ne 0 ]; then
    echo "COMMAND FAILED (rc=$rc): $*" | tee -a "$LOG"
    exit "$rc"
  fi
}

echo "== 1/6 重新生成既有修缮链夹具与交班案夹具 ==" | tee -a "$LOG"
run python3 scripts/build_fixtures.py
run python3 scripts/build_handover_fixtures.py

echo "== 2/6 随仓整轮与续票小测（vote.py=整轮；rev.py=修订沿用） ==" | tee -a "$LOG"
run python3 baseline_checks/vote.py
run python3 baseline_checks/rev.py

echo "== 3/6 标准库验收测试（旧 17 项 + 交班 11 项） ==" | tee -a "$LOG"
run python3 -m unittest discover -s tests -v

echo "== 4/6 交班公证台全演练（Git 工作树、V11/登记突变、甲乙两窗口、整册/逐条章、更正矩阵） ==" | tee -a "$LOG"
run python3 -m renovote.cli handover-demo

echo "== 5/6 全新进程重开：校验两本交接册账并查询已接/待接 ==" | tee -a "$LOG"
run python3 -m renovote.cli handover-verify --book out/handover/shift_whole/book
run python3 -m renovote.cli handover-verify --book out/handover/shift_item/book
run python3 -m renovote.cli handover-status --book out/handover/shift_whole/book
run python3 -m renovote.cli handover-status --book out/handover/shift_item/book

echo "== 6/6 当前计票 Git 工作树 ==" | tee -a "$LOG"
run git worktree list

echo "" | tee -a "$LOG"
echo "全部完成。完整日志：$LOG" | tee -a "$LOG"
echo "关键报告：out/handover/handover_report.json、out/handover/handover_report.md" | tee -a "$LOG"
echo "整册公示页：out/handover/shift_whole/book/council_complete_handover_notice.html" | tee -a "$LOG"
echo "逐条章对照：out/handover/shift_item/book/council_complete_handover_notice.html" | tee -a "$LOG"
