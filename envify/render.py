from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Literal, Mapping

from .scan import Flags, Occurrence, ScanResult, SourceKind

Column = Literal["code", "dotenv", "compose", "gha"]
COLUMNS: tuple[Column, ...] = ("code", "dotenv", "compose", "gha")
COLUMN_KINDS: Mapping[Column, frozenset[SourceKind]] = {
    "code": frozenset({"code_js", "code_py"}), "dotenv": frozenset({"dotenv"}),
    "compose": frozenset({"compose_env", "compose_interp"}), "gha": frozenset({"gha_env", "gha_secret", "gha_var"}),
}
_FLAGS = ("missing_in_example", "unused_in_code", "gha_secret_unreferenced")
_KIND_COLUMN = {kind: col for col, kinds in COLUMN_KINDS.items() for kind in kinds}

def _esc(value: object) -> str: return html.escape(str(value), quote=True)

def column_for(kind: SourceKind) -> Column: return _KIND_COLUMN[kind]

def group_columns(occurrences: tuple[Occurrence, ...]) -> dict[Column, tuple[Occurrence, ...]]:
    return {col: tuple(o for o in occurrences if o.kind in COLUMN_KINDS[col]) for col in COLUMNS}

def flag_labels(flags: Flags) -> tuple[str, ...]:
    return tuple(name for name in _FLAGS if getattr(flags, name))

def render_badge(occurrence: Occurrence) -> str:
    ref = f"{occurrence.path}:{occurrence.line}"
    cls = "badge" + (" has-value" if occurrence.has_value else "") + (" defaulted" if occurrence.is_defaulted else "")
    tip = f"{occurrence.kind} | has_value={occurrence.has_value} | is_defaulted={occurrence.is_defaulted}"
    return f'<button type="button" class="{cls}" data-ref="{_esc(ref)}" title="{_esc(tip)}">{_esc(ref)}</button>'

def render_flags(flags: Flags) -> str:
    labels = flag_labels(flags)
    return "".join(f'<span class="flag {name}">{name}</span>' for name in labels) or '<span class="flag clean">clean</span>'

def report_dict(result: ScanResult) -> dict[str, object]:
    variables = [{
        "name": v.name,
        "occurrences": [{"kind": o.kind, "path": o.path, "line": o.line, "has_value": o.has_value, "is_defaulted": o.is_defaulted} for o in v.occurrences],
        "flags": {name: getattr(v.flags, name) for name in _FLAGS},
    } for v in result.variables]
    return {"schema_version": "0.1", "root": result.root, "files_scanned": result.files_scanned,
            "variables": variables, "check": {"ok": not result.check_failures, "failures": list(result.check_failures)}}

def render_json(result: ScanResult) -> str: return json.dumps(report_dict(result), indent=2) + "\n"

def write_json(result: ScanResult, path: str | Path) -> None:
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(render_json(result), encoding="utf-8", newline="\n")

_CSS = """
:root{color-scheme:dark;--bg:#0b1020;--panel:#121a2e;--line:#283552;--txt:#e6edf7;--mut:#93a4c3;--acc:#7dd3fc;--warn:#fbbf24;--bad:#fb7185;--ok:#34d399}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(1100px 550px at 8% -10%,#1b2a4a 0,transparent 55%),var(--bg);color:var(--txt);font:14px/1.45 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}
.wrap{max-width:1500px;margin:0 auto;padding:26px 20px 60px}header{display:flex;gap:18px;justify-content:space-between;align-items:flex-end;flex-wrap:wrap;margin-bottom:16px}h1{margin:0;font-size:30px;letter-spacing:-.03em}
.sub{margin:4px 0 0;color:var(--mut);font-size:12px}code{font-family:ui-monospace,SFMono-Regular,Consolas,monospace}.stats{display:flex;gap:10px;flex-wrap:wrap}.stat{min-width:108px;padding:10px 14px;background:var(--panel);border:1px solid var(--line);border-radius:12px}.stat b{display:block;font-size:22px;line-height:1.1}.stat span{color:var(--mut);font-size:11px;text-transform:uppercase;letter-spacing:.08em}.stat b.bad{color:var(--bad)}.stat b.good{color:var(--ok)}
.bar{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:0 0 12px}#filter{flex:1;min-width:240px;padding:10px 12px;color:var(--txt);background:var(--panel);border:1px solid var(--line);border-radius:10px;outline:none}#filter:focus{border-color:var(--acc);box-shadow:0 0 0 3px #7dd3fc22}#shown{color:var(--mut);font-size:12px}
.table-wrap{overflow:auto;border:1px solid var(--line);border-radius:14px;background:#0e1527}table{width:100%;border-collapse:separate;border-spacing:0;min-width:900px}th,td{padding:10px 12px;border-bottom:1px solid var(--line);border-right:1px solid #1c2740;vertical-align:top;text-align:left}th:last-child,td:last-child{border-right:0}thead th{position:sticky;top:0;z-index:1;background:#10192d;color:var(--mut);font-size:11px;letter-spacing:.1em;text-transform:uppercase}
tbody tr:hover{background:#121d35}tbody th{font-weight:600;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;position:sticky;left:0;background:#0e1527}tbody tr:hover th{background:#121d35}.v{color:var(--acc)}.flags{margin-top:6px;display:flex;gap:4px;flex-wrap:wrap}.flag{font:10px/1.4 ui-monospace,monospace;padding:2px 6px;border-radius:999px;border:1px solid var(--line);color:var(--mut);white-space:nowrap}
.flag.missing_in_example{color:#fde68a;border-color:#f59e0b55;background:#f59e0b14}.flag.unused_in_code{color:#fda4af;border-color:#fb718555;background:#fb718514}.flag.gha_secret_unreferenced{color:#c4b5fd;border-color:#a78bfa55;background:#a78bfa14}.flag.clean{color:#6ee7b7;border-color:#34d39944;background:#34d39910}
td[data-refs]{cursor:pointer;transition:background .12s}td[data-refs]:hover{background:#17233f}.badge{display:inline-block;margin:1px 4px 1px 0;padding:3px 7px;border:1px solid #334568;border-radius:7px;background:#17233f;color:#dbeafe;font:11px/1.35 ui-monospace,SFMono-Regular,Consolas,monospace;cursor:pointer;max-width:100%;overflow-wrap:anywhere;text-align:left}.badge:hover{border-color:var(--acc);color:#fff}.badge.has-value{border-left:3px solid var(--ok)}.badge.defaulted{border-right:3px solid var(--warn)}.badge.sel,td.sel{outline:2px solid var(--acc);outline-offset:-2px;background:#1b2c4d}.none{color:#4b5b7a}
#toast{position:fixed;left:50%;bottom:22px;transform:translate(-50%,20px);opacity:0;pointer-events:none;transition:.18s;background:#17233f;border:1px solid var(--acc);color:#e0f2fe;padding:9px 14px;border-radius:999px;font:12px ui-monospace,monospace;max-width:90vw;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;z-index:9}#toast.show{opacity:1;transform:translate(-50%,0)}@media(max-width:700px){h1{font-size:24px}.wrap{padding:18px 12px 40px}}
"""

_JS = """
const q=document.getElementById('filter'),shown=document.getElementById('shown'),rows=[...document.querySelectorAll('tbody tr')];
function applyFilter(){const v=q.value.trim().toLowerCase();let n=0;for(const r of rows){const hit=!v||r.dataset.search.includes(v);r.hidden=!hit;if(hit)n++}shown.textContent=n+' shown'}
q.addEventListener('input',applyFilter);
document.addEventListener('click',e=>{const b=e.target.closest('.badge[data-ref]'),c=e.target.closest('td[data-refs]'),el=b||c;if(!el)return;const ref=b?b.dataset.ref:c.dataset.refs;document.querySelectorAll('.sel').forEach(x=>x.classList.remove('sel'));el.classList.add('sel');if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(ref).catch(()=>{});const t=document.getElementById('toast');t.textContent='Copied '+ref;t.classList.add('show');clearTimeout(window._toastTimer);window._toastTimer=setTimeout(()=>t.classList.remove('show'),1600)});
document.addEventListener('keydown',e=>{if((e.key==='Enter'||e.key===' ')&&e.target.matches('td[data-refs]')){e.preventDefault();e.target.click()}});
"""

def render_html(result: ScanResult) -> str:
    rows: list[str] = []; drift = 0
    for var in result.variables:
        labels = flag_labels(var.flags); drift += bool(labels); cols = group_columns(var.occurrences); cells = []
        for col in COLUMNS:
            occ = cols[col]
            if not occ:
                cells.append('<td class="cell empty"><span class="none">—</span></td>'); continue
            refs = ", ".join(f"{o.path}:{o.line}" for o in occ)
            badges = "".join(render_badge(o) for o in occ)
            cells.append(f'<td class="cell" data-refs="{_esc(refs)}" tabindex="0">{badges}</td>')
        flag_text = " ".join(labels)
        search = f"{var.name} {flag_text} {flag_text.replace('_', ' ')} " + ("drift" if labels else "clean")
        rows.append(f'<tr data-search="{_esc(search.strip())}"><th scope="row"><span class="v">{_esc(var.name)}</span><div class="flags">{render_flags(var.flags)}</div></th>{"".join(cells)}</tr>')
    total = len(result.variables); fails = len(result.check_failures)
    state, state_cls = (f"FAIL ({fails})", "bad") if fails else ("ok", "good")
    body = "\n".join(rows)
    return f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>envify · {_esc(result.root)}</title><style>{_CSS}</style></head>
<body><div class="wrap">
<header><div><h1>envify</h1><p class="sub">lineage matrix · <code>{_esc(result.root)}</code></p></div>
<div class="stats"><div class="stat"><b>{total}</b><span>variables</span></div><div class="stat"><b>{drift}</b><span>drift</span></div><div class="stat"><b>{result.files_scanned}</b><span>files scanned</span></div><div class="stat"><b class="{state_cls}">{state}</b><span>check</span></div></div></header>
<div class="bar"><input id="filter" type="search" autocomplete="off" aria-label="Filter variables" placeholder="Filter by variable name or drift status (missing_in_example, unused_in_code, gha_secret_unreferenced)…"><span id="shown">{total} shown</span></div>
<div class="table-wrap"><table><thead><tr><th>variable</th><th>code</th><th>dotenv</th><th>compose</th><th>gha</th></tr></thead>
<tbody>
{body}
</tbody></table></div>
</div><div id="toast" role="status" aria-live="polite"></div>
<script>{_JS}</script></body></html>"""

def write_html(result: ScanResult, path: str | Path) -> None:
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(render_html(result), encoding="utf-8", newline="\n")
