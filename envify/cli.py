from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from .render import flag_labels, group_columns, write_html, write_json
from .scan import ScanResult, scan

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="envify", description="Trace env-var lineage without reading secret values.")
    p.add_argument("path", nargs="?", default=".", help="directory to scan (default: .)")
    p.add_argument("--json", default="envify.json", metavar="FILE", help="JSON report path (default: envify.json)")
    p.add_argument("--html", default="envify.html", metavar="FILE", help="HTML report path (default: envify.html)")
    p.add_argument("--check", action="store_true", help="exit 1 if an unguarded code read is unprovisioned")
    return p

def summary_table(result: ScanResult) -> str:
    width = max([len("VARIABLE"), *(len(v.name) for v in result.variables)])
    failures = set(result.check_failures)
    head = f"{'VARIABLE'.ljust(width)}  {'CODE':>4}  {'DOTENV':>6}  {'COMPOSE':>7}  {'GHA':>4}  {'CHECK':<5}  DRIFT"
    lines = [head, "-" * len(head)]
    for var in result.variables:
        cols = group_columns(var.occurrences)
        drift = ",".join(flag_labels(var.flags)) or "-"
        check = "fail" if var.name in failures else "ok"
        lines.append(f"{var.name.ljust(width)}  {len(cols['code']):>4}  {len(cols['dotenv']):>6}  {len(cols['compose']):>7}  {len(cols['gha']):>4}  {check:<5}  {drift}")
    return "\n".join(lines)

def run(path: str | Path, json_path: str | Path, html_path: str | Path, check: bool) -> int:
    result = scan(path)
    write_json(result, json_path)
    write_html(result, html_path)
    drift = sum(bool(flag_labels(v.flags)) for v in result.variables)
    state = f"FAIL ({len(result.check_failures)})" if result.check_failures else "ok"
    print(f"envify: {len(result.variables)} vars | {drift} drift | {result.files_scanned} files | check {state}")
    print(summary_table(result))
    return 1 if check and result.check_failures else 0

def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args.path, args.json, args.html, args.check)
    except OSError:
        print("envify: I/O error", file=sys.stderr)
        return 2

if __name__ == "__main__": raise SystemExit(main())
