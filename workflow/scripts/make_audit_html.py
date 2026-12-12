"""Generate a self-contained HTML audit trail for an ebook cleanup run."""
from __future__ import annotations

import argparse
import html
from datetime import datetime
from pathlib import Path

from common import load_json

CSS = """
body{font-family:system-ui,Segoe UI,Arial,sans-serif;margin:2rem auto;max-width:1100px;color:#222;padding:0 1rem}
h1{margin-bottom:.2rem}h2{border-bottom:2px solid #ddd;padding-bottom:.2rem;margin-top:2rem}
table{border-collapse:collapse;width:100%;margin:.5rem 0}
td,th{border:1px solid #ccc;padding:.35rem .55rem;text-align:left;vertical-align:top}
th{background:#f2f2f2}.ok{color:#0a7a0a;font-weight:600}.bad{color:#b00020;font-weight:600}
.muted{color:#777}.cards{display:flex;gap:1rem;flex-wrap:wrap;margin:1rem 0}
.card{border:1px solid #ddd;border-radius:8px;padding:.7rem 1.1rem;min-width:150px}
.card b{font-size:1.5rem;display:block}
"""


def _esc(v) -> str:
    return html.escape(_fmt(v))


def _fmt(v) -> str:
    if v is None or v == "" or v == [] or v == ():
        return "-"
    if isinstance(v, (list, tuple)):
        v = "; ".join(str(x) for x in v if x)
        return v or "-"
    return str(v)


def _before_meta(it: dict | None) -> dict:
    if not it:
        return {}
    meta = dict(it.get("meta") or {})
    epub = it.get("epub_meta") or {}
    for k, v in epub.items():
        meta.setdefault(k, v)
    return meta


def render_html(manifest: list[dict], inventory: list[dict], verify_rows: list[dict],
                audit: dict, generated_at: str | None = None) -> str:
    generated_at = generated_at or datetime.now().strftime("%Y-%m-%d %H:%M")
    inv = {it["path"]: it for it in inventory}
    ver = {r["dst"]: r for r in verify_rows}
    verified = sum(1 for r in verify_rows if r.get("ok"))
    with_isbn = sum(1 for e in manifest if e.get("isbn"))
    problems = audit.get("problems") or []

    p = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">',
         "<title>Ebook cleanup audit trail</title>", f"<style>{CSS}</style></head><body>",
         "<h1>Ebook cleanup audit trail</h1>",
         f'<p class="muted">Generated: {_esc(generated_at)}</p>',
         '<div class="cards">',
         f'<div class="card">Files <b>{len(manifest)}</b></div>',
         f'<div class="card">Verified <b>{verified}/{len(verify_rows)}</b></div>',
         f'<div class="card">With ISBN <b>{with_isbn}</b></div>',
         f'<div class="card">Audit problems <b>{len(problems)}</b></div>',
         "</div>"]

    p += ["<h2>Renames</h2>", "<table><tr><th>Original</th><th>Cleaned</th></tr>"]
    for e in manifest:
        p.append(f"<tr><td>{_esc(e.get('src'))}</td><td>{_esc(e.get('dst'))}</td></tr>")
    p.append("</table>")

    p += ["<h2>Metadata changes</h2>",
          "<table><tr><th>File</th><th>Field</th><th>Before</th><th>After</th></tr>"]
    rows = 0
    for e in manifest:
        before = _before_meta(inv.get(e.get("src")))
        for field in ("title", "author", "publisher", "date", "isbn", "issn"):
            b, a = before.get(field), e.get(field)
            if _fmt(b) != _fmt(a):
                rows += 1
                p.append(f"<tr><td>{_esc(Path(e.get('dst', '')).name)}</td><td>{_esc(field)}</td>"
                         f"<td>{_esc(b)}</td><td>{_esc(a)}</td></tr>")
    if rows == 0:
        p.append('<tr><td colspan="4" class="muted">no metadata changes</td></tr>')
    p.append("</table>")

    p += ["<h2>Verification</h2>",
          "<table><tr><th>Output</th><th>Status</th><th>Problems</th></tr>"]
    for e in manifest:
        r = ver.get(e.get("dst"), {"ok": False, "problems": ["not verified"]})
        status = '<span class="ok">verified</span>' if r.get("ok") else '<span class="bad">FAILED</span>'
        p.append(f"<tr><td>{_esc(e.get('dst'))}</td><td>{status}</td><td>{_esc(r.get('problems'))}</td></tr>")
    p.append("</table>")

    p.append("<h2>Second-pass audit</h2>")
    p.append(f'<p class="{"bad" if problems else "ok"}">'
             f'{"AUDIT FAILED: " + _esc("; ".join(problems)) if problems else "audit ok - every entry accounted for"}</p>')
    p.append("<table><tr><th>Check</th><th>Findings</th></tr>")
    for key in ("missing_from_done", "still_in_source", "outputs_missing", "unverified",
                "unprocessed_source", "orphan_done"):
        vals = audit.get(key) or []
        note = " <span class=\"muted\">(informational)</span>" if key == "orphan_done" else ""
        p.append(f"<tr><td>{_esc(key)}{note}</td><td>{_esc(vals[:20])}"
                 + (f' <span class="muted">(+{len(vals) - 20} more)</span>' if len(vals) > 20 else "")
                 + "</td></tr>")
    p.append("</table></body></html>")
    return "\n".join(p)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("manifest", type=Path)
    ap.add_argument("inventory", type=Path)
    ap.add_argument("verify_report", type=Path)
    ap.add_argument("audit", type=Path)
    ap.add_argument("-o", "--output", type=Path, required=True)
    ap.add_argument("--generated-at", default=None)
    args = ap.parse_args(argv)
    doc = render_html(load_json(args.manifest), load_json(args.inventory),
                      load_json(args.verify_report), load_json(args.audit),
                      generated_at=args.generated_at)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(doc, encoding="utf-8")
    print(f"audit trail -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
