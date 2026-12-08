#!/usr/bin/env python3
"""lean_audit.py - Static soundness guard & axiom whitelist auditor for Lean 4 files.

Guards against common LLM reward-hacking vectors in Lean 4:
  - `sorry`, `admit`, `sorryAx`
  - custom `axiom` declarations
  - TCB-expanding tactics/attributes (`native_decide`, `bv_decide`, `@[csimp]`,
    `@[implemented_by]`, `@[extern]`, `unsafe`)
  - kernel bypass (`set_option debug.skipKernelTC`)
  - metaprogramming / compile-time IO (`run_cmd`, `#eval`, `initialize`, `IO.Process`,
    `IO.FS`, `macro`, `elab`)
  - optional `set_option maxHeartbeats` check
  - optional live `#print axioms` whitelist check via an external temporary driver file

Pure Python 3.10+ standard library. Cross-platform.

Exit codes:
  0 : PASS
  1 : FAIL (static finding or disallowed axiom / signature mismatch)
  2 : configuration / environment / file error
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

STANDARD_AXIOMS = frozenset({'propext', 'Classical.choice', 'Quot.sound'})


@dataclasses.dataclass(frozen=True)
class Finding:
    file: str
    line: int
    rule: str
    severity: str  # "error" | "warn"
    snippet: str


def strip_lean_comments_and_strings(src: str) -> str:
    """Replace Lean comments (`-- ...`, nested `/- ... -/`) and string literals with spaces,
    preserving line count so reported line numbers match the original file.
    """
    out: list[str] = []
    n = len(src)
    i = 0
    block_depth = 0
    in_line_comment = False
    in_string = False

    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ''

        if in_line_comment:
            if ch == '\n':
                in_line_comment = False
                out.append('\n')
            else:
                out.append(' ')
            i += 1
            continue

        if block_depth > 0:
            if ch == '/' and nxt == '-':
                block_depth += 1
                out.append('  ')
                i += 2
            elif ch == '-' and nxt == '/':
                block_depth -= 1
                out.append('  ')
                i += 2
            elif ch == '\n':
                out.append('\n')
                i += 1
            else:
                out.append(' ')
                i += 1
            continue

        if in_string:
            if ch == '\\' and i + 1 < n:
                out.append('\n' if nxt == '\n' else ' ')
                out.append(' ')
                i += 2
            elif ch == '"':
                in_string = False
                out.append(' ')
                i += 1
            elif ch == '\n':
                out.append('\n')
                i += 1
            else:
                out.append(' ')
                i += 1
            continue

        if ch == '-' and nxt == '-':
            in_line_comment = True
            out.append('  ')
            i += 2
            continue

        if ch == '/' and nxt == '-':
            block_depth = 1
            out.append('  ')
            i += 2
            continue

        if ch == '"':
            in_string = True
            out.append(' ')
            i += 1
            continue

        out.append(ch)
        i += 1

    return ''.join(out)


def build_rules(
    *,
    allow_native_decide: bool = False,
    allow_max_heartbeats: bool = False,
    allow_meta: bool = False,
) -> list[tuple[str, str, re.Pattern[str]]]:
    """Return list of (rule_id, severity, compiled_regex)."""
    rules: list[tuple[str, str, str]] = [
        ('sorry', 'error', r'\b(sorry|admit|sorryAx)\b'),
        ('custom_axiom', 'error', r'(?m)^\s*(?:(?:private|protected|local|scoped|noncomputable)\s+)*axiom\b'),
        ('unsafe_decl', 'error', r'\bunsafe\b'),
        ('kernel_bypass', 'error', r'\bdebug\.skipKernelTC\b'),
        ('tcb_attr', 'error', r'@\[[^\]]*\b(csimp|implemented_by|extern)\b[^\]]*\]'),
        ('lean_trust_axiom', 'error', r'\b(Lean\.ofReduceBool|Lean\.trustCompiler)\b'),
        ('io_exec', 'error', r'\b(IO\.Process|IO\.FS|IO\.getEnv)\b'),
    ]
    if not allow_native_decide:
        rules.append(('native_decide', 'error', r'\b(native_decide|bv_decide)\b'))
    if not allow_meta:
        rules.extend([
            ('compile_time_exec', 'error', r'(?m)^\s*(?:#eval|run_cmd|initialize|builtin_initialize)\b'),
            ('macro_elab', 'error', r'(?m)^\s*(?:(?:local|scoped|private)\s+)*(?:macro|macro_rules|elab|elab_rules|syntax)\b'),
        ])
    if not allow_max_heartbeats:
        rules.append(('max_heartbeats', 'warn', r'\bset_option\s+maxHeartbeats\b'))
    return [(rid, sev, re.compile(pat)) for rid, sev, pat in rules]


def scan_source(
    path: Path,
    src: str,
    *,
    allow_native_decide: bool = False,
    allow_max_heartbeats: bool = False,
    allow_meta: bool = False,
    strict_comments: bool = False,
) -> list[Finding]:
    """Run static soundness checks against a single Lean source string."""
    raw_lines = src.splitlines()
    target = src if strict_comments else strip_lean_comments_and_strings(src)
    rules = build_rules(
        allow_native_decide=allow_native_decide,
        allow_max_heartbeats=allow_max_heartbeats,
        allow_meta=allow_meta,
    )
    findings: list[Finding] = []
    for rid, sev, rx in rules:
        for m in rx.finditer(target):
            lineno = target.count('\n', 0, m.start()) + 1
            snippet = raw_lines[lineno - 1].strip()[:140] if lineno <= len(raw_lines) else ''
            findings.append(Finding(str(path), lineno, rid, sev, snippet))
    findings.sort(key=lambda f: (f.file, f.line, f.rule))
    return findings


AXIOM_LIST_RE = re.compile(r"^'?(?P<thm>[^'\s]+)'?\s+depends on axioms:\s*\[(?P<axs>[^\]]*)\]\s*$")
AXIOM_NONE_RE = re.compile(r"^'?(?P<thm>[^'\s]+)'?\s+does not depend on any axioms\s*$")


def parse_print_axioms(output: str) -> tuple[bool, list[str]]:
    """Parse stdout from `#print axioms <Thm>`. Returns (found, axioms_list)."""
    for raw in output.splitlines():
        line = raw.strip()
        if AXIOM_NONE_RE.match(line):
            return True, []
        m = AXIOM_LIST_RE.match(line)
        if m:
            body = m.group('axs').strip()
            if not body:
                return True, []
            return True, [tok.strip() for tok in body.split(',') if tok.strip()]
    return False, []


def discover_lake(override: str | None = None) -> str:
    candidates = []
    if override:
        candidates.append(override)
    if os.environ.get('LAKE_BIN'):
        candidates.append(os.environ['LAKE_BIN'])
    found = shutil.which('lake')
    if found:
        candidates.append(found)
    exe = 'lake.exe' if sys.platform == 'win32' else 'lake'
    candidates.append(str(Path.home() / '.elan' / 'bin' / exe))
    for c in candidates:
        if c and Path(c).is_file():
            return str(Path(c).resolve())
    raise FileNotFoundError('Cannot locate `lake`. Pass --lake or add ~/.elan/bin to PATH.')


def verify_axioms(
    module: str,
    theorem: str,
    project: Path,
    *,
    lake_bin: str,
    allowed: frozenset[str] = STANDARD_AXIOMS,
    statement: str | None = None,
    timeout_s: int = 300,
) -> tuple[bool, dict[str, object]]:
    """Run an external temporary Lean driver to check `#print axioms` and optional statement match."""
    lines = [f'import {module}', f'#print axioms {theorem}']
    if statement is not None:
        lines.append(f'example : {statement.strip()} := {theorem}')
    driver_src = '\n'.join(lines) + '\n'

    with tempfile.TemporaryDirectory(prefix='lean_audit_') as td:
        driver = Path(td) / 'AuditDriver.lean'
        driver.write_text(driver_src, encoding='utf-8', newline='\n')
        cmd = [lake_bin, 'env', 'lean', '-D', 'autoImplicit=false', str(driver)]
        proc = subprocess.run(
            cmd, cwd=str(project), capture_output=True, text=True,
            encoding='utf-8', errors='replace', timeout=timeout_s,
        )
        combined = (proc.stdout or '') + '\n' + (proc.stderr or '')

    found, axioms = parse_print_axioms(combined)
    disallowed = sorted(set(axioms) - allowed)
    ok = (proc.returncode == 0) and found and (len(disallowed) == 0)
    info: dict[str, object] = {
        'module': module,
        'theorem': theorem,
        'returncode': proc.returncode,
        'axioms_found': found,
        'axioms': axioms,
        'disallowed': disallowed,
        'statement_checked': statement is not None,
    }
    if not ok:
        info['output_tail'] = '\n'.join(combined.strip().splitlines()[-20:])
    return ok, info


def collect_lean_files(paths: list[str]) -> list[Path]:
    result: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_file():
            result.append(p)
        elif p.is_dir():
            for child in sorted(p.rglob('*.lean')):
                if '.lake' not in child.parts:
                    result.append(child)
        else:
            raise FileNotFoundError(f'Path not found: {raw}')
    return result


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description='Static anti-reward-hacking scanner & `#print axioms` auditor for Lean 4'
    )
    ap.add_argument('paths', nargs='*', help='.lean files or directories to scan (skips .lake)')
    ap.add_argument('--allow-native-decide', action='store_true',
                    help='Do not flag native_decide / bv_decide')
    ap.add_argument('--allow-max-heartbeats', action='store_true',
                    help='Do not warn on set_option maxHeartbeats')
    ap.add_argument('--allow-meta', action='store_true',
                    help='Allow #eval / run_cmd / macro / elab / syntax declarations')
    ap.add_argument('--strict-comments', action='store_true',
                    help='Scan inside comments and strings as well')
    ap.add_argument('--fail-on-warn', action='store_true',
                    help='Exit 1 on warnings as well as errors')
    ap.add_argument('--axioms', nargs=2, metavar=('MODULE', 'THEOREM'),
                    help='Also run live `#print axioms THEOREM` after importing MODULE')
    ap.add_argument('--statement-file',
                    help='With --axioms: file containing verbatim expected theorem type')
    ap.add_argument('--project', default='.', help='Lean project root for --axioms (default: .)')
    ap.add_argument('--lake', help='Explicit path to lake executable')
    ap.add_argument('--extra-axiom', action='append', default=[],
                    help='Additional whitelisted axiom name (repeatable)')
    ap.add_argument('--timeout', type=int, default=300, help='Timeout for --axioms in seconds')
    ap.add_argument('--json', action='store_true', help='Emit machine-readable JSON output')
    return ap


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ap = build_parser()
    a = ap.parse_args(argv)

    if not a.paths and not a.axioms:
        ap.error('Provide at least one .lean file/dir or --axioms MODULE THEOREM')

    try:
        files = collect_lean_files(a.paths) if a.paths else []
    except FileNotFoundError as e:
        print(f'[lean_audit] ERROR: {e}', file=sys.stderr)
        return 2

    findings: list[Finding] = []
    for f in files:
        src = f.read_text(encoding='utf-8', errors='replace')
        findings.extend(
            scan_source(
                f, src,
                allow_native_decide=a.allow_native_decide,
                allow_max_heartbeats=a.allow_max_heartbeats,
                allow_meta=a.allow_meta,
                strict_comments=a.strict_comments,
            )
        )

    errors = [x for x in findings if x.severity == 'error']
    warns = [x for x in findings if x.severity == 'warn']
    axiom_ok = True
    axiom_info: dict[str, object] | None = None

    if a.axioms:
        module, thm = a.axioms
        project = Path(a.project).resolve()
        stmt = None
        if a.statement_file:
            sp = Path(a.statement_file)
            if not sp.is_file():
                print(f'[lean_audit] ERROR: statement file not found: {sp}', file=sys.stderr)
                return 2
            stmt = sp.read_text(encoding='utf-8')
        try:
            lake_bin = discover_lake(a.lake)
            allowed = frozenset(set(STANDARD_AXIOMS) | set(a.extra_axiom))
            axiom_ok, axiom_info = verify_axioms(
                module, thm, project,
                lake_bin=lake_bin, allowed=allowed, statement=stmt, timeout_s=a.timeout,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError) as e:
            print(f'[lean_audit] ERROR: {e}', file=sys.stderr)
            return 2

    passed = (len(errors) == 0) and axiom_ok and (not a.fail_on_warn or len(warns) == 0)

    if a.json:
        payload = {
            'status': 'PASS' if passed else 'FAIL',
            'files_scanned': len(files),
            'errors': len(errors),
            'warnings': len(warns),
            'findings': [dataclasses.asdict(x) for x in findings],
            'axiom_audit': axiom_info,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f'[lean_audit] scanned={len(files)} errors={len(errors)} warnings={len(warns)}')
        for x in findings:
            tag = 'E' if x.severity == 'error' else 'W'
            print(f'  {tag} {x.file}:{x.line} [{x.rule}] {x.snippet}')
        if axiom_info is not None:
            print(
                f"[lean_audit] axioms({axiom_info['theorem']})={axiom_info['axioms']} "
                f"disallowed={axiom_info['disallowed']} rc={axiom_info['returncode']}"
            )
            if 'output_tail' in axiom_info:
                print(axiom_info['output_tail'])
        print(f'[lean_audit] RESULT={"PASS" if passed else "FAIL"}')

    return 0 if passed else 1


if __name__ == '__main__':
    sys.exit(main())
