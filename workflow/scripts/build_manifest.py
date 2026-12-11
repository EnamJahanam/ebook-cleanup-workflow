"""Build a candidate rename/metadata manifest from an inventory (AI curates it after)."""
from __future__ import annotations

import argparse
import re
from pathlib import Path

from common import load_json, save_json

MONTHS = "January February March April May June July August September October November December".split()

NAME_FIX = {"chip": "CHIP", "digit": "Digit", "gamesmaster": "GamesMaster",
            "retro gamer": "Retro Gamer", "t3 magazine": "T3"}

# Known exceptions that the generic rules cannot get right.
OVERRIDES = {
    "Gadgets Issue 12 - 2016  UK": "Gadgets - Issue 12 (2016, UK)",
    "PC How To Guide Vol 2 - 2016  UK": "PC How-To Guide - Volume 2 (2016, UK)",
    "The Ultimate App Guide Vol 2 - 2016  UK": "The Ultimate App Guide - Volume 2 (2016, UK)",
    "RasPi Issue 25 - 2016  UK": "RasPi - Issue 25 (2016, UK)",
}


def _fix_date(s: str) -> str:
    m = re.match(r"([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})", s)
    if m and m.group(1) in MONTHS:
        return f"{int(m.group(2))} {m.group(1)} {m.group(3)}"
    return s


def _norm_base(base: str) -> str:
    base = re.sub(r"\b(\d+)(st|nd|rd|th) ED\b", r"\1\2 Edition", base)
    base = re.sub(r"\b(\d+)(st|nd|rd|th) RE\b", r"\1\2 Edition", base)
    base = re.sub(r"\bVol (\d+)\b", r"Volume \1", base)
    m = re.match(r"^(.*?)\s+Issue\s+(\d+)\s+-\s+(20\d{2})$", base, re.I)
    if m:
        base = f"{m.group(1)} - Issue {m.group(2)} ({m.group(3)})"
    else:
        m = re.match(r"^(.*?)\s+(\d+)\s+-\s+(20\d{2})$", base)
        if m and m.group(1).lower() not in ("computeractive", "micro mart"):
            base = f"{m.group(1)} - Issue {m.group(2)} ({m.group(3)})"
    m = re.match(r"^(.*?)\s+-\s+(.+)$", base)
    if m:
        base = f"{m.group(1)} - {_fix_date(m.group(2))}"
    for k, v in NAME_FIX.items():
        if base.lower().startswith(k):
            base = v + base[len(k):]
    base = re.sub(r"^(RasPi|Gadgets) Issue (\d+)", r"\1 - Issue \2", base)
    return base.replace("  ", " ").strip()


def normalize_magazine(stem: str) -> str:
    if stem in OVERRIDES:
        return OVERRIDES[stem]
    m = re.match(r"^(.*?)\s+(MY|PH|SG|IN|UK|USA|AU)$", stem)
    base, country = (m.group(1), m.group(2)) if m else (stem, "")
    base = _norm_base(base)
    if country:
        base = base[:-1] + f", {country})" if base.endswith(")") else f"{base} ({country})"
    return base


def build_entries(inventory: list[dict]) -> list[dict]:
    entries = []
    for it in inventory:
        stem, ext = Path(it["path"]).stem, it["ext"]
        entry = {"src": it["path"], "dst": "", "type": "book", "title": stem,
                 "author": "", "publisher": "", "date": "", "subject": "",
                 "keywords": "", "isbn": "", "issn": []}
        if it.get("error"):
            entry.update(type="review", dst=f"_REVIEW/{stem}{ext}")
        elif ext == ".pdf":
            name = normalize_magazine(stem)
            entry.update(type="magazine", dst=f"Magazines/{name}.pdf", title=name,
                         subject=f"{name.split(' - ')[0]} magazine issue",
                         keywords=name.split(" - ")[0])
        else:
            entry["dst"] = f"Books/{stem}{ext}"
        entries.append(entry)
    return entries


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("inventory", type=Path)
    ap.add_argument("-o", "--output", type=Path, required=True)
    args = ap.parse_args(argv)
    entries = build_entries(load_json(args.inventory))
    save_json(entries, args.output)
    print(f"{len(entries)} manifest entries -> {args.output} (now curate it)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
