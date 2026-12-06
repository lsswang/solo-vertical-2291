"""Printable HTML ledger pages for named handover certificates.

The JSON records are the machine-verifiable source of truth; these pages are
the "真实册页" handed to the secretariat and council.  Every page carries
hashes/seal codes so a printed or saved page can be matched back to the
ledger.
"""
from __future__ import annotations

import html
from typing import Any


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _table(rows: list[tuple[str, Any]], *, headers: tuple[str, str] = ("字段", "内容")) -> str:
    body = "\n".join(
        f"<tr><th>{esc(k)}</th><td>{esc(v) if not isinstance(v, (dict, list)) else '<pre>' + esc(_pretty(v)) + '</pre>'}</td></tr>"
        for k, v in rows
    )
    return (
        f'<table class="kv"><thead><tr><th>{esc(headers[0])}</th><th>{esc(headers[1])}</th></tr></thead>'
        f"<tbody>{body}</tbody></table>"
    )


def _pretty(value: Any) -> str:
    import json

    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)


def _lines_table(lines: list[dict[str, Any]]) -> str:
    head = (
        "<tr><th>顺位</th><th>工项</th><th>角色</th><th>明细</th>"
        "<th>核准额度(CU)</th><th>公示条件</th></tr>"
    )
    rows = []
    for i, line in enumerate(lines, 1):
        tags = "、".join(line.get("condition_tags") or []) or "—"
        rows.append(
            "<tr>"
            f"<td>{i}</td>"
            f"<td>{esc(line.get('item_code'))}</td>"
            f"<td>{esc(line.get('role'))}</td>"
            f"<td>{esc(line.get('detail_id'))} {esc(line.get('detail_name') or '')}</td>"
            f"<td class='num'>{esc(line.get('approved_quota') or line.get('amount_quota'))}</td>"
            f"<td>{esc(tags)}</td>"
            "</tr>"
        )
    return f'<table class="grid"><thead>{head}</thead><tbody>{"".join(rows)}</tbody></table>'


def _ballot_table(ids: list[str], ballots: dict[str, dict[str, Any]] | None = None) -> str:
    rows = []
    for bid in ids:
        b = (ballots or {}).get(bid, {})
        rows.append(
            "<tr>"
            f"<td>{esc(bid)}</td>"
            f"<td>{esc(b.get('group_id') or '')}</td>"
            f"<td>{esc(b.get('group_name') or '')}</td>"
            f"<td>{esc(b.get('kind') or b.get('consent', {}).get('mode') or '')}</td>"
            "</tr>"
        )
    return (
        '<table class="grid"><thead><tr><th>票号</th><th>组别</th><th>组名</th><th>同意类型</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table>'
    )


def _seal_block(title: str, code: str, *, seal_text: str = "公证\n验讫") -> str:
    return (
        '<div class="seal-wrap">'
        f'<div class="seal">{esc(seal_text.replace(chr(10), " "))}</div>'
        f'<div class="seal-code"><div class="seal-title">{esc(title)}</div>'
        f"<code>{esc(code)}</code></div></div>"
    )


_CSS = """
:root { --ink:#1f2933; --muted:#5b6770; --line:#b8c2cc; --accent:#7a1f1f; --bg:#fffdf8; }
* { box-sizing: border-box; }
body { margin:0; background:#e9edf2; color:var(--ink); font-family: "Noto Serif CJK SC","Songti SC","SimSun",serif; }
.page { width: 980px; margin: 24px auto; background:var(--bg); padding:44px 52px; box-shadow:0 2px 18px rgba(0,0,0,.18); border:1px solid #d6dce3; }
h1 { font-size:28px; text-align:center; margin:0 0 6px; letter-spacing:2px; color:var(--accent); }
.subtitle { text-align:center; color:var(--muted); margin-bottom:24px; font-size:14px; }
h2 { font-size:19px; border-left:6px solid var(--accent); padding-left:10px; margin:28px 0 12px; }
h3 { font-size:16px; margin:18px 0 8px; }
table { width:100%; border-collapse:collapse; margin:10px 0 16px; font-size:13px; }
th,td { border:1px solid var(--line); padding:7px 9px; vertical-align:top; text-align:left; }
th { background:#f1e7d8; font-weight:700; }
table.kv th:first-child { width:190px; background:#f6f1e7; }
table.grid td.num { text-align:right; font-variant-numeric:tabular-nums; }
pre { white-space:pre-wrap; word-break:break-all; margin:0; font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:11px; }
code { font-family:ui-monospace,SFMono-Regular,Menlo,monospace; word-break:break-all; }
.badge { display:inline-block; border:1px solid var(--accent); color:var(--accent); border-radius:999px; padding:2px 10px; font-size:12px; margin-right:6px; }
.notice { border:1px dashed var(--accent); background:#fff7ed; padding:12px 16px; border-radius:6px; margin:14px 0; }
.seal-wrap { display:flex; align-items:center; justify-content:flex-end; gap:18px; margin:24px 0 8px; }
.seal { width:86px; height:86px; border:3px solid rgba(154,28,28,.78); color:rgba(154,28,28,.82); border-radius:50%; display:flex; align-items:center; justify-content:center; text-align:center; font-size:15px; font-weight:800; transform:rotate(-12deg); letter-spacing:2px; }
.seal-code { max-width:620px; font-size:11px; color:var(--muted); }
.seal-title { font-weight:700; color:var(--ink); margin-bottom:4px; }
.footer { margin-top:30px; padding-top:12px; border-top:1px solid var(--line); color:var(--muted); font-size:12px; display:flex; justify-content:space-between; }
@media print { body { background:white; } .page { box-shadow:none; margin:0; width:auto; padding:18mm; } }
"""


def _shell(title: str, subtitle: str, body: str) -> str:
    return (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
        f"<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{esc(title)}</title><style>{_CSS}</style></head><body>"
        f"<main class='page'><h1>{esc(title)}</h1><div class='subtitle'>{subtitle}</div>"
        f"{body}<div class='footer'><span>离线、纯标准库、虚构 CU 演练 · 本页由哈希链台账生成</span>"
        "<span>RENOVOTE-HANDOVER-2184</span></div></main></body></html>"
    )


def render_certificate_page(cert: dict[str, Any], *, page_id: str, instrument_id: str, entry_no: int) -> str:
    d = cert["decision"]
    succ = cert["named_successor"]
    win = cert["window"]
    parts: list[str] = []
    parts.append(
        "<div class='notice'>"
        f"<span class='badge'>具名交接证书</span>"
        f"<span class='badge'>{esc(cert.get('certificate_id'))}</span>"
        f"<span class='badge'>册页 {esc(page_id)}</span>"
        f"<span class='badge'>生效文书 {esc(instrument_id)} / 第 {entry_no} 页</span>"
        "</div>"
    )
    parts.append(_table([
        ("证书编号", cert.get("certificate_id")),
        ("签发时间", cert.get("issued_at")),
        ("交班班次", cert.get("shift_id")),
        ("议程顺位", f"AG-ORDER {cert.get('agenda_order')} · {cert.get('agenda_id')}"),
        ("议程事项", cert.get("agenda_title")),
        ("接收接手人", f"{succ.get('name')}（{succ.get('successor_id')}）"),
        ("接手人职责", succ.get("role")),
        ("登记版本", f"{succ.get('registration_id')} / {succ.get('roster_version')}"),
        ("开放窗口", f"{win.get('window_id')}：{win.get('label')}（{win.get('opens_at')} ~ {win.get('closes_at')}）"),
        ("证书哈希", cert.get("certificate_hash")),
    ]))

    parts.append("<h2>一、本证书实际证明的有效决定</h2>")
    parts.append(_table([
        ("议案编号", d.get("proposal_no")),
        ("标题", d.get("title")),
        ("适用修订", f"{d.get('revision')}（decision={d.get('decision_id')}）"),
        ("所属届/轮", f"{d.get('term_id')} · {d.get('round_id')}"),
        ("适用窗口", d.get("applicable_window_id")),
        ("效力状态", d.get("status")),
        ("有效区间", f"{d.get('effective_from')} → {d.get('effective_to') or '班次后继续留存'}"),
        ("授权书编号", d.get("authorization_id")),
        ("决定摘要", d.get("validity_rule")),
    ]))
    parts.append("<h3>组成行（按授权逐行落额，禁止跨项拼接）</h3>")
    parts.append(_lines_table(d.get("composition", [])))

    tally = d.get("consent_basis") or {}
    if tally:
        parts.append("<h3>绑定的有效票</h3>")
        parts.append(_table([
            ("计票规则", tally.get("rule")),
            ("有效票数/门槛", f"{tally.get('valid_ballot_count')} / {tally.get('majority_threshold')}"),
            ("赞成数", tally.get("support_count")),
            ("支持票号", "、".join(tally.get("support_ballot_ids", []))),
            ("关键票", "、".join(tally.get("pivotal_ballot_ids", [])) or "无（修正延续口径见下）"),
        ]))
        parts.append(_ballot_table(tally.get("support_ballot_ids", []), {b["ballot_id"]: b for b in d.get("ballot_evidence", [])}))

    if d.get("tally_override"):
        parts.append("<h3>修正版严格计票与沿用口径</h3>")
        parts.append(_table([
            ("严格新组合计票", d["tally_override"].get("strict_text")),
            ("公示修正政策", d.get("amendment_basis", {}).get("mechanism")),
            ("实际沿用的边界票", "、".join(d.get("correction", {}).get("carried_ballot_ids", []))),
            ("补签确认票", d.get("correction", {}).get("supplementary_ballot_id")),
            ("钉死旧修订、不得转移", "、".join(d.get("correction", {}).get("direct_pinned_not_transferable", []))),
        ]))

    if d.get("correction"):
        c = d["correction"]
        parts.append("<h2>二、更正关系（可沿链查回）</h2>")
        parts.append(_table([
            ("关系类型", c.get("relation")),
            ("前决定", c.get("predecessor_decision_id")),
            ("前证书", c.get("predecessor_certificate_id")),
            ("前决定摘要", c.get("predecessor_binding_digest")),
            ("变更说明", c.get("change_summary")),
            ("窗口效力", c.get("window_effect")),
        ]))
        chain = cert.get("correction_chain") or []
        if chain:
            chain_rows = []
            for node in chain:
                chain_rows.append(
                    f"{node.get('certificate_id')} → {node.get('decision_id')} "
                    f"[{node.get('revision')}] hash={node.get('certificate_hash')[:16]}…"
                )
            parts.append("<div class='notice'><pre>" + esc("\n".join(chain_rows)) + "</pre></div>")

    parts.append("<h2>三、随附文件与可附范围</h2>")
    att_rows = []
    for a in cert.get("attachments", []):
        att_rows.append(
            "<tr>"
            f"<td>{esc(a.get('kind'))}</td><td>{esc(a.get('path'))}</td>"
            f"<td class='num'>{esc(a.get('bytes'))}</td>"
            f"<td><code>{esc(a.get('sha256', '')[:24])}…</code></td>"
            "</tr>"
        )
    parts.append(
        '<table class="grid"><thead><tr><th>类别</th><th>文件</th><th>字节</th><th>SHA-256</th></tr></thead>'
        f'<tbody>{"".join(att_rows)}</tbody></table>'
    )
    parts.append(
        "<div class='notice'>身份借用防护：本证书只绑定上述已签名/已验真票与本窗口有效决定；"
        "相同标题、同名议案或任何口头补签均不构成对前届同意的借用。</div>"
    )

    endorsements = cert.get("seal_endorsements") or []
    if endorsements:
        parts.append("<h2>四、交班逐条章背书</h2>")
        for e in endorsements:
            parts.append(_seal_block(
                f"{e.get('seal_text')} · {e.get('holder_id')} · {e.get('window_id')}",
                e.get("seal_code", ""),
                seal_text=e.get("seal_text", "逐条\n章"),
            ))
    parts.append(_seal_block("公证台 HMAC-SHA256 封印", cert.get("notary_seal", {}).get("code", ""), seal_text="公证\n台印"))
    return _shell(
        "具名交班证书册页",
        f"{cert.get('shift_id')} · 议程 {cert.get('agenda_order')} · {cert.get('agenda_id')}",
        "".join(parts),
    )


def render_volume_page(volume: dict[str, Any], *, page_id: str) -> str:
    parts = [
        "<div class='notice'>"
        f"<span class='badge'>整册交班册页</span><span class='badge'>{esc(volume.get('volume_id'))}</span>"
        f"<span class='badge'>{esc(page_id)}</span></div>"
    ]
    parts.append(_table([
        ("班次", volume.get("shift_id")),
        ("整册编号", volume.get("volume_id")),
        ("编成时间", volume.get("issued_at")),
        ("条目数", len(volume.get("entries", []))),
        ("整册根哈希", volume.get("volume_root")),
    ]))
    rows = []
    for e in volume.get("entries", []):
        rows.append(
            "<tr>"
            f"<td>{e.get('entry_no')}</td><td>{esc(e.get('agenda_order'))}</td>"
            f"<td>{esc(e.get('certificate_id'))}</td><td>{esc(e.get('case_id'))}</td>"
            f"<td>{esc(e.get('successor_name'))}</td><td>{esc(e.get('window_id'))}</td>"
            f"<td><code>{esc(e.get('certificate_hash', '')[:20])}…</code></td>"
            f"<td>{esc(e.get('page_id'))}</td></tr>"
        )
    parts.append(
        '<table class="grid"><thead><tr><th>册页序</th><th>议程</th><th>证书</th><th>事项</th>'
        "<th>接手人</th><th>窗口</th><th>证书哈希</th><th>页号</th></tr></thead>"
        f'<tbody>{"".join(rows)}</tbody></table>'
    )
    seal = volume.get("whole_volume_seal")
    if seal:
        parts.append(_seal_block(
            f"{seal.get('seal_text')} · 持有人 {seal.get('holder_id')} · 仅限 {seal.get('window_id')}",
            seal.get("seal_code", ""),
            seal_text="整册\n交班章",
        ))
    else:
        parts.append(
            "<div class='notice'>本整册目前只有逐条章/证书哈希集合；"
            "没有握有整册交班章的秘书在授权窗口用整册章封印，故不能证明整册完整性，"
            "理事会完整交班公示不予接受。</div>"
        )
    return _shell("完整交班整册册页", f"{volume.get('shift_id')} · {volume.get('volume_id')}", "".join(parts))


def render_notice_page(notice: dict[str, Any]) -> str:
    accepted = []
    for a in notice.get("accepted", []):
        accepted.append(
            "<tr>"
            f"<td>{a.get('agenda_order')}</td><td>{esc(a.get('case_id'))}</td>"
            f"<td>{esc(a.get('proposal_no'))}@{esc(a.get('revision'))}</td>"
            f"<td>{esc(a.get('successor_name'))}（{esc(a.get('successor_id'))}）</td>"
            f"<td>{esc(a.get('window_id'))}</td><td>{esc(a.get('certificate_id'))}</td></tr>"
        )
    pending = []
    for p in notice.get("pending", []):
        pending.append(
            f"<li>议程 {p.get('agenda_order')} {esc(p.get('agenda_id'))}：{esc(p.get('title'))} —— "
            f"<b>{esc('、'.join(p.get('reason_codes', [])))}</b>（{esc(p.get('reason'))}）</li>"
        )
    body = [
        "<div class='notice'>",
        f"<span class='badge'>理事会完整交班公示</span>"
        f"<span class='badge'>{esc(notice.get('notice_id'))}</span>"
        f"<span class='badge'>可公示={notice.get('publication_accepted_by_council')}</span></div>",
        _table([
            ("公示时间", notice.get("issued_at")),
            ("整册编号", notice.get("volume_id")),
            ("整册根哈希", notice.get("volume_root")),
            ("授权方式", notice.get("authorization_mode")),
            ("公示结论", notice.get("publication_decision")),
        ]),
        "<h2>已分开领取并编入生效文书的决定</h2>",
        '<table class="grid"><thead><tr><th>议程</th><th>事项</th><th>议案/修订</th><th>接手人</th><th>窗口</th><th>证书</th></tr></thead>'
        f'<tbody>{"".join(accepted)}</tbody></table>',
        "<h2>下届仍需接办/待接项</h2>",
        f"<ul>{''.join(pending) or '<li>无</li>'}</ul>",
    ]
    seal = notice.get("whole_volume_seal")
    if seal:
        body.append(_seal_block(
            f"理事会公示认可：{seal.get('seal_text')} / {seal.get('holder_id')}",
            seal.get("seal_code", ""),
            seal_text="理事会\n公示",
        ))
    return _shell("理事会完整交班公示册页", notice.get("notice_id", ""), "".join(body))
