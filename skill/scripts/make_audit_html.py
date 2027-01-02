"""Generate a self-contained HTML audit trail."""
from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path

from common import announce
from report import (audit_note, fmt, keyword_diffs, metadata_diffs, problem_text, report_parser,
                    report_rows, summarize, write_report)


def table(headers, rows):
    headings = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    cells = ["<tr>" + "".join(f"<td>{html.escape(fmt(v))}</td>" for v in row) + "</tr>" for row in rows]
    return f"<table><thead><tr>{headings}</tr></thead><tbody>{''.join(cells)}</tbody></table>"


def render_html(manifest, inventory, verify_rows, audit, generated_at=None):
    generated_at = generated_at or datetime.now().astimezone().isoformat(timespec="minutes")
    rows = report_rows(manifest, inventory, verify_rows)
    counts = summarize(rows)
    audit = audit or {"stale": True}
    problems = audit.get("problems", [])
    audit_status = "AUDIT FAILED" if problems else "Audit passed" if audit.get("run_id") else "Historical audit"
    if audit.get("historical"):
        audit_status = "Historical audit"
    elif audit.get("stale"):
        audit_status = "Re-audit required"
    verification = [(r["src"], r["dst"], r["outcome"].upper(), r.get("original_status"), problem_text(r))
                    for r in rows]
    changes = [(row["dst"] or row["src"], *diff) for row in rows for diff in metadata_diffs(row)]
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Ebook cleanup audit</title>'
        '<style>body{font:16px system-ui;margin:2rem;color:#182737}table{border-collapse:collapse}'
        'th,td{border:1px solid #b9c6d2;padding:.5rem;text-align:left;vertical-align:top}'
        'th{background:#e8eff5}</style></head><body><h1>Ebook cleanup audit</h1>'
        f'<p>Generated {html.escape(generated_at)}</p>'
        f'<p>{counts["verified"]}/{len(rows)} outputs verified · {counts["isbn_added"]} ISBNs added</p>'
        + table(("Outcome", "Count"), sorted(counts.items()))
        + '<h2>Verification</h2>'
        + table(("Source", "Output", "Outcome", "Original", "Problem or reason"), verification)
        + '<h2>Metadata readback</h2>'
        + table(("File", "Field", "Before", "After", "Proposed", "Status"), changes)
        + table(("File", "Store", "Preserved", "Added", "Removed"), keyword_diffs(rows))
        + f'<h2>{audit_status}</h2><p>{html.escape(audit_note(audit))}</p>'
        + table(("Check", "Findings"), ((key, value) for key, value in audit.items()
                                        if isinstance(value, list)))
        + '</body></html>'
    )


def main(argv=None):
    parser = report_parser(__doc__)
    parser.add_argument("audit", type=Path)
    parser.add_argument("--generated-at")
    args = parser.parse_args(argv)
    try:
        write_report(args, ".html", lambda *inputs: render_html(*inputs, generated_at=args.generated_at))
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        announce(f"FAIL: {exc}")
        return 1
    announce(f"audit trail -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
