from __future__ import annotations

import ast
import os
import re
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Literal

SourceKind = Literal[
    "code_js", "code_py", "dotenv", "compose_env",
    "compose_interp", "gha_env", "gha_secret", "gha_var",
]

@dataclass(frozen=True, slots=True)
class Occurrence:
    name: str; kind: SourceKind; path: str; line: int
    has_value: bool = False; is_defaulted: bool = False

@dataclass(frozen=True, slots=True)
class Flags:
    missing_in_example: bool; unused_in_code: bool; gha_secret_unreferenced: bool

@dataclass(frozen=True, slots=True)
class Variable:
    name: str; occurrences: tuple[Occurrence, ...]; flags: Flags

@dataclass(frozen=True, slots=True)
class ScanResult:
    root: str; files_scanned: int
    variables: tuple[Variable, ...]; check_failures: tuple[str, ...]

MAX_FILE_BYTES = 1_000_000
_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "dist", "build", "__pycache__"}
_JS_EXTS = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"}
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_NAME = r"[A-Za-z_][A-Za-z0-9_]*"
_KIND_ORDER: dict[SourceKind, int] = {
    "code_js": 0, "code_py": 0, "dotenv": 1,
    "compose_env": 2, "compose_interp": 2,
    "gha_env": 3, "gha_secret": 3, "gha_var": 3,
}
_JS_RES = (
    (re.compile(rf"(?<![\w$.])process\.env\.({_NAME})"), 1),
    (re.compile(rf"(?<![\w$.])process\.env\[\s*(['\"])({_NAME})\1\s*\]"), 2),
    (re.compile(rf"(?<![\w$.])import\.meta\.env\.({_NAME})"), 1),
    (re.compile(rf"(?<![\w$.])import\.meta\.env\[\s*(['\"])({_NAME})\1\s*\]"), 2),
)
_ASSIGN = re.compile(r"\s*(?:(?:[+\-*/%&|^]|&&|\|\||\?\?|<<|>>|>>>|\*\*)?=(?!=)|\+\+|--)")
_INTERP = re.compile(rf"\$\{{({_NAME})(?:(:-|-)[^}}]*)?\}}")
_GHA_SECRET = re.compile(rf"\$\{{\{{\s*secrets\.({_NAME})\s*\}}\}}")
_GHA_VAR = re.compile(rf"\$\{{\{{\s*vars\.({_NAME})\s*\}}\}}")

def _kind(path: Path) -> str | None:
    name, suffix, parent = path.name, path.suffix.lower(), path.parent
    if parent.name == "workflows" and parent.parent.name == ".github" and suffix in {".yml", ".yaml"}: return "workflow"
    if name.startswith("docker-compose") and suffix in {".yml", ".yaml"}: return "compose"
    if name == ".env" or name.startswith(".env."): return "dotenv"
    if suffix in _JS_EXTS: return "js"
    return "py" if suffix == ".py" else None

def _rel(path: Path, root: Path) -> str:
    try: return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError: return Path(path).name

def _iter_lines(path: Path) -> Iterator[tuple[int, str]]:
    p = Path(path)
    if p.stat().st_size > MAX_FILE_BYTES: return
    with p.open("r", encoding="utf-8", errors="replace") as fh:
        for lineno, line in enumerate(fh, 1): yield lineno, line.rstrip("\r\n")

def _outside(line: str, start: int, end: int, target: str, comment: bool = False) -> int:
    quote = None; i = start
    while i < end:
        c = line[i]
        if quote is not None:
            if c == "\\" and quote == '"': i += 2; continue
            if c == quote: quote = None
        elif c in "'\"": quote = c
        elif c == target and (not comment or i == 0 or line[i - 1] in " \t"): return i
        i += 1
    return -1

def _comment_start(line: str) -> int:
    return len(line) if (pos := _outside(line, 0, len(line), "#", comment=True)) < 0 else pos

def _ident(line: str, start: int, end: int) -> str | None:
    name = line[start:end].strip(" \t")
    if len(name) >= 2 and name[0] == name[-1] and name[0] in "'\"": name = name[1:-1]
    return name if _IDENT.fullmatch(name) else None

def _rhs_nonempty(line: str, start: int, end: int) -> bool:
    i = start
    while i < end and line[i] in " \t": i += 1
    if i >= end: return False
    if line[i] not in "'\"": return True
    quote = line[i]; j = i + 1
    while j < end:
        if line[j] == "\\": j += 2; continue
        if line[j] == quote: return j > i + 1
        j += 1
    return j > i + 1

def _block_header(line: str, start: int, end: int, key: str) -> bool:
    if not line.startswith(key, start, end): return False
    j = start + len(key)
    if j < end and (line[j].isalnum() or line[j] in "_-"): return False
    while j < end and line[j] in " \t": j += 1
    if j >= end or line[j] != ":": return False
    j += 1
    while j < end and line[j] in " \t": j += 1
    return j >= end

def read_text(path: Path) -> str:
    p = Path(path)
    if p.stat().st_size > MAX_FILE_BYTES: return ""
    return p.read_text(encoding="utf-8", errors="replace")

def iter_files(root: Path) -> Iterator[Path]:
    base = Path(root).resolve()
    if not base.exists(): raise FileNotFoundError(root)
    if not base.is_dir(): raise NotADirectoryError(root)
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS and not (Path(dirpath) / d).is_symlink()]
        for filename in filenames:
            p = Path(dirpath) / filename
            try:
                if not p.is_symlink() and _kind(p) is not None and p.stat().st_size <= MAX_FILE_BYTES: yield p
            except OSError: continue

def scan(root: str | Path = ".") -> ScanResult:
    path = Path(root); base = path.resolve()
    if not path.exists(): raise FileNotFoundError(path)
    if not path.is_dir(): raise NotADirectoryError(path)
    occurrences: list[Occurrence] = []; count = 0
    for file_path in iter_files(base):
        try: found = scan_file(file_path, base)
        except OSError: continue
        count += 1; occurrences.extend(found)
    variables = build_variables(occurrences)
    return ScanResult(path.as_posix(), count, variables, compute_check_failures(variables))

def scan_file(path: Path, root: Path) -> list[Occurrence]:
    scanners = {"js": scan_js, "py": scan_py, "dotenv": scan_dotenv, "compose": scan_compose, "workflow": scan_workflow}
    scanner = scanners.get(_kind(Path(path)))
    return scanner(path, root) if scanner else []

def _js_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []; i = 0; n = len(text)
    while i < n:
        c = text[i]
        if c in "'\"`":
            start = i; quote = c; i += 1
            while i < n:
                if text[i] == "\\": i += 2; continue
                if text[i] == quote: i += 1; break
                i += 1
            spans.append((start, min(i, n)))
        elif c == "/" and i + 1 < n and text[i + 1] in "/*":
            start = i
            if text[i + 1] == "/":
                i += 2
                while i < n and text[i] not in "\r\n": i += 1
            else:
                i += 2
                while i + 1 < n and (text[i], text[i + 1]) != ("*", "/"): i += 1
                i = min(n, i + 2)
            spans.append((start, i))
        else: i += 1
    return spans

def _js_write(text: str, start: int, end: int) -> bool:
    j = start - 1
    while j >= 0 and text[j].isspace(): j -= 1
    k = j
    while k >= 0 and (text[k].isalnum() or text[k] in "_$"): k -= 1
    return (j - k == 6 and text[k + 1:j + 1] == "delete") or bool(_ASSIGN.match(text, end))

def scan_js(path: Path, root: Path) -> list[Occurrence]:
    text = read_text(path)
    if not text: return []
    rel = _rel(path, root); spans = _js_spans(text); span_starts = [s for s, _ in spans]
    line_starts = [0] + [i + 1 for i, ch in enumerate(text) if ch == "\n"]; out = []
    for pattern, group in _JS_RES:
        for match in pattern.finditer(text):
            start, end = match.start(), match.end()
            if spans:
                idx = bisect_right(span_starts, start) - 1
                if idx >= 0 and start < spans[idx][1]: continue
            if _js_write(text, start, end): continue
            out.append(Occurrence(match.group(group), "code_js", rel, bisect_right(line_starts, start)))
    return out

def _attr_chain(node: ast.AST, *names: str) -> bool:
    for name in reversed(names):
        if not isinstance(node, ast.Attribute) or node.attr != name: return False
        node = node.value
    return isinstance(node, ast.Name) and node.id == "os"

def _const_key(node: ast.AST) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) and _IDENT.fullmatch(node.value) else None

def scan_py(path: Path, root: Path) -> list[Occurrence]:
    text = read_text(path)
    if not text: return []
    try: tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError): return []
    rel = _rel(path, root); out: list[Occurrence] = []
    for node in ast.walk(tree):
        key = None; default = False
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) and _attr_chain(node.value, "environ"):
            key = _const_key(node.slice)
        elif isinstance(node, ast.Call) and node.args and isinstance(node.func, ast.Attribute):
            if _attr_chain(node.func, "environ", "get") or _attr_chain(node.func, "getenv"):
                key = _const_key(node.args[0])
                default = len(node.args) > 1 or any(kw.arg == "default" for kw in node.keywords)
        if key is not None: out.append(Occurrence(key, "code_py", rel, node.lineno, is_defaulted=default))
    return out

def scan_dotenv(path: Path, root: Path) -> list[Occurrence]:
    rel = _rel(path, root); out: list[Occurrence] = []
    for lineno, line in _iter_lines(path):
        s = 0; n = len(line)
        while s < n and line[s] in " \t": s += 1
        if s >= n or line[s] == "#": continue
        if line.startswith("export", s) and s + 6 < n and line[s + 6] in " \t":
            s += 6
            while s < n and line[s] in " \t": s += 1
        eq = line.find("=", s)
        if eq < 0: continue
        key = _ident(line, s, eq)
        if key is None: continue
        j = eq + 1
        while j < n and line[j] in " \t": j += 1
        has = not (j < n and line[j] == "#") and _rhs_nonempty(line, eq + 1, n)
        out.append(Occurrence(key, "dotenv", rel, lineno, has_value=has))
    return out

def _scan_yaml(path: Path, root: Path, workflow: bool) -> list[Occurrence]:
    rel = _rel(path, root); out: list[Occurrence] = []; env_indent = entry_indent = None
    for lineno, line in _iter_lines(path):
        end = _comment_start(line); i = 0
        while i < end and line[i] in " \t": i += 1
        if i >= end: continue
        if workflow:
            for m in _GHA_SECRET.finditer(line, 0, end): out.append(Occurrence(m.group(1), "gha_secret", rel, lineno))
            for m in _GHA_VAR.finditer(line, 0, end): out.append(Occurrence(m.group(1), "gha_var", rel, lineno))
        else:
            out.extend(Occurrence(m.group(1), "compose_interp", rel, lineno, is_defaulted=m.group(2) is not None)
                       for m in _INTERP.finditer(line, 0, end))
        if env_indent is not None and i <= env_indent: env_indent = entry_indent = None
        header = i
        if workflow and line[header] == "-" and (header + 1 >= end or line[header + 1] in " \t"):
            header += 1
            while header < end and line[header] in " \t": header += 1
        if _block_header(line, header, end, "env" if workflow else "environment"):
            env_indent = i; entry_indent = None; continue
        if env_indent is None or i <= env_indent: continue
        if entry_indent is None: entry_indent = i
        if i != entry_indent: continue
        kind = "gha_env" if workflow else "compose_env"
        if not workflow and line[i] == "-" and (i + 1 >= end or line[i + 1] in " \t"):
            j = i + 1
            while j < end and line[j] in " \t": j += 1
            quoted = j < end and line[j] in "'\""
            if quoted: j += 1
            eq = _outside(line, j, end, "="); key_end = eq if eq >= 0 else end
            if quoted and eq < 0 and key_end > j and line[key_end - 1] in "'\"": key_end -= 1
            key = _ident(line, j, key_end)
            if key is not None: out.append(Occurrence(key, kind, rel, lineno, has_value=eq >= 0 and _rhs_nonempty(line, eq + 1, end)))
        else:
            colon = _outside(line, i, end, ":")
            if colon >= 0:
                key = _ident(line, i, colon)
                if key is not None: out.append(Occurrence(key, kind, rel, lineno, has_value=_rhs_nonempty(line, colon + 1, end)))
    return out

def scan_compose(path: Path, root: Path) -> list[Occurrence]: return _scan_yaml(path, root, False)

def scan_workflow(path: Path, root: Path) -> list[Occurrence]: return _scan_yaml(path, root, True)

def build_variables(occurrences: Iterable[Occurrence]) -> tuple[Variable, ...]:
    grouped: dict[str, list[Occurrence]] = {}
    for occ in occurrences: grouped.setdefault(occ.name, []).append(occ)
    variables: list[Variable] = []
    for name in sorted(grouped):
        unique = {(o.kind, o.path, o.line): o for o in grouped[name]}
        ordered = tuple(sorted(unique.values(), key=lambda o: (_KIND_ORDER[o.kind], o.path, o.line)))
        variables.append(Variable(name, ordered, compute_flags(ordered)))
    return tuple(variables)

def compute_flags(occurrences: tuple[Occurrence, ...]) -> Flags:
    kinds = {occ.kind for occ in occurrences}
    has_code = bool(kinds & {"code_js", "code_py"}); has_dotenv = "dotenv" in kinds
    has_compose = bool(kinds & {"compose_env", "compose_interp"})
    has_example = any(occ.kind == "dotenv" and Path(occ.path).name == ".env.example" for occ in occurrences)
    return Flags(
        missing_in_example=(has_code or has_compose or has_dotenv) and not has_example,
        unused_in_code=(has_dotenv or has_compose) and not has_code,
        gha_secret_unreferenced=bool(occurrences) and all(occ.kind == "gha_secret" for occ in occurrences),
    )

def is_check_failure(variable: Variable) -> bool:
    if not any(occ.kind in {"code_js", "code_py"} and not occ.is_defaulted for occ in variable.occurrences):
        return False
    for occ in variable.occurrences:
        if occ.kind in {"compose_env", "compose_interp", "gha_env", "gha_secret", "gha_var"}: return False
        if occ.kind == "dotenv" and Path(occ.path).name == ".env.example": return False
    return True

def compute_check_failures(variables: Iterable[Variable]) -> tuple[str, ...]: return tuple(sorted(var.name for var in variables if is_check_failure(var)))
