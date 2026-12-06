# 交班公证台演练报告

- 班次：`HANDOVER-2026-12-06`
- 总判定：**ALL PASS**
- Git 工作树：`/workspace/worktrees/current-tally` @ `f42eefe59fd8`

## 随仓小测

| 检查 | 结果 | 输出 |
|---|---:|---|
| 续票修订：V08–V11 实际沿用并叠加 V21 `baseline_checks/rev.py` | PASS | Later lawful vote V21 extends the new branch; pinned votes remain with their revision. |
| 整轮计票：唯一 P-LNW@rev-1 授权与组成行 `baseline_checks/vote.py` | PASS | P-LNW@rev-1 authorized; only DRN, NLT, and WAL are eligible. |

## 本届单一决定突变试办

- 证书：`HC-PILOT-P-LNW-REV1-NAMED`
- 撤 V11：10/11，授权为空；原证书与册页仍验真。
- 恢复 V11：决定摘要 digest 不变。
- 登记变更：仅 SCR-LIN-01 一人；原证书文件哈希不变。

## 同号议案更正矩阵（撤回 / 改版 / 重新签发）

- 矩阵总判定：**PASS**；报告 `/workspace/out/handover/correction_matrix/correction_matrix_report.json`
- 证书链：HC-LINEAGE-01-ORIGINAL, HC-LINEAGE-02-REVISION, HC-LINEAGE-03-WITHDRAWAL, HC-LINEAGE-04-REISSUE
- 原始 M1–M3、改版 R1–R4、重签 N1–N4 分轮绑定，重签链可经撤回证书查回原始证书；口头主张未入票。

## 实际授权：整册章秘书（W2 可用）

- 总检查：PASS
- 完整交班公示：**可公示** — ACCEPTED [WHOLE_VOLUME_SEAL]: whole-volume handover seal verifies complete volume

| 接收人 | 窗口 | 领到版本 | 证书 | 册页 |
|---|---|---|---|---|
| 林砚（SCR-LIN-01） | HW-W1 | `P-LNW@rev-1` | `HC-HANDOVER-2026-12-06-AG-01-REV-1` | `pages/PAGE-AG-01-REV-1.html` |
| 沈续（SCR-SHEN-02） | HW-W2 | `P-LNW@rev-2` | `HC-HANDOVER-2026-12-06-AG-02-REV-2` | `pages/PAGE-AG-02-REV-2.html` |

待接：
- AG3 AG-03：待接：P-PAV 路面修补虽有合格验收，但整轮仅 2/11，无真实授权证书 / NO_MAJORITY_AUTHORIZATION

## 对照授权：两轮逐条章

- 总检查：PASS
- 完整交班公示：**不可公示** — REJECTED [WHOLE_VOLUME_SEAL_REQUIRED]: council complete handover publication requires the whole-volume seal; separate item seals prove only their own entries

| 接收人 | 窗口 | 领到版本 | 证书 | 册页 |
|---|---|---|---|---|
| 林砚（SCR-LIN-01） | HW-W1 | `P-LNW@rev-1` | `HC-HANDOVER-2026-12-06-AG-01-REV-1` | `pages/PAGE-AG-01-REV-1.html` |
| 沈续（SCR-SHEN-02） | HW-W2 | `P-LNW@rev-2` | `HC-HANDOVER-2026-12-06-AG-02-REV-2` | `pages/PAGE-AG-02-REV-2.html` |

待接：
- AG3 AG-03：待接：P-PAV 路面修补虽有合格验收，但整轮仅 2/11，无真实授权证书 / NO_MAJORITY_AUTHORIZATION

## 关键判定

1. 甲在 HW-W1 只领 `P-LNW@rev-1`，绑定 V01–V11 与原组成行。
2. 乙在 HW-W2 只领 `P-LNW@rev-2-AMEND`，绑定 V08–V11 实际沿用、V21 补签及变更后的 DRN-ALT 行；V01–V07 直签不转移。
3. 同名/同标题或口头补签不能借用前届同意；更正关系由证书链和 digest 查回。
4. 整册章仅在 HW-W2 可用，可封印完整整册并满足理事会公示；逐条章只能证明各自册页。
