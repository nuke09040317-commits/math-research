#!/usr/bin/env python3
"""safe_lean.py - Safe, memory-bounded single-file Lean 4 compiler for low-RAM Windows.

Designed for 8-16 GB RAM Windows machines where compiling Mathlib-heavy Lean 4 files
can evict GPU driver allocations and trigger BSOD 0x116 (VIDEO_TDR_FAILURE /
0xC000009A STATUS_INSUFFICIENT_RESOURCES).

Key safeguards (Windows):
  1. Single-instance lock + check for existing lean.exe / lake.exe (incl. LSP workers).
  2. Preflight check on available physical RAM and available commit charge.
  3. Windows Job Object: hard commit cap + KILL_ON_JOB_CLOSE (no zombie lean) +
     BelowNormal priority (keeps desktop & GPU responsive).
  4. Hard WorkingSet cap via SetProcessWorkingSetSizeEx (no admin required) to prevent
     cold .olean pages from exhausting physical RAM.
  5. Watchdog: kills entire process tree if free RAM/commit stays below threshold or
     wall-clock timeout is exceeded.
  6. Blocks diagnostics/trace/profiler options by default to avoid log & RAM blowup.

Key speedups & token savings:
  1. Caches `lake env` delta and launches `lean.exe` directly, avoiding Windows' idle
     `lake.exe` parent (~444 MB WS + ~963 MB commit saved per run).
  2. Supports Lean 4 incremental snapshots (`--incr header|full`) with paired `.deps`
     sidecar handling. (EXPERIMENTAL: always run final verification WITHOUT `--incr`.)
  3. Streams logs line-by-line and writes a compact `<log>.summary.txt` (typically
     5-24x smaller than raw logs for LLM context efficiency).

Cross-platform utilities (`--help`, `--summarize-log`, `--clean-snaps`) run on any OS.

Exit codes:
  0 / 1 : original exit code from `lean`
  3     : preflight rejection (missing file, blocked option, low RAM, unsupported OS)
  4     : another `lean` / `lake` / `safe_lean` instance is already running
  124   : killed by wall-clock timeout
  137   : killed by memory watchdog or hard Job memory limit
"""
from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

IS_WINDOWS = sys.platform == 'win32'
TEMP_DIR = Path(tempfile.gettempdir())
LOCK = TEMP_DIR / 'safe_lean.lock'
DEFAULT_SNAP_DIR = Path(os.environ.get('SAFE_LEAN_SNAP_DIR') or (TEMP_DIR / 'safe_lean_snaps'))
BASE_OPTS = [
    '-D', 'autoImplicit=false',
    '-D', 'relaxedAutoImplicit=false',
    '-D', 'maxSynthPendingDepth=3',
    '-D', 'pp.unicode.fun=true',
]
ENV_SENTINEL_FILES = ('lakefile.toml', 'lakefile.lean', 'lake-manifest.json', 'lean-toolchain')
MIN_SNAP_DISK_MB = 2500
MB = 1024 * 1024

# ---------------------------------------------------------------- Win32 ----
if IS_WINDOWS:
    import ctypes.wintypes as wt

    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    ntdll = ctypes.WinDLL('ntdll')

    JobObjectBasicProcessIdList = 3
    JobObjectExtendedLimitInformation = 9
    JobObjectMemoryUsageInformation = 28
    JOB_OBJECT_LIMIT_PRIORITY_CLASS = 0x20
    JOB_OBJECT_LIMIT_JOB_MEMORY = 0x200
    JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION = 0x400
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
    BELOW_NORMAL_PRIORITY_CLASS = 0x4000
    CREATE_SUSPENDED = 0x4
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    PROCESS_VM_READ = 0x0010
    QUOTA_LIMITS_HARDWS_MIN_DISABLE = 0x2
    QUOTA_LIMITS_HARDWS_MAX_ENABLE = 0x4
    STILL_ACTIVE = 259

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in (
            'ReadOperationCount', 'WriteOperationCount', 'OtherOperationCount',
            'ReadTransferCount', 'WriteTransferCount', 'OtherTransferCount')]

    class BASIC_LIMIT(ctypes.Structure):
        _fields_ = [
            ('PerProcessUserTimeLimit', ctypes.c_longlong),
            ('PerJobUserTimeLimit', ctypes.c_longlong),
            ('LimitFlags', wt.DWORD),
            ('MinimumWorkingSetSize', ctypes.c_size_t),
            ('MaximumWorkingSetSize', ctypes.c_size_t),
            ('ActiveProcessLimit', wt.DWORD),
            ('Affinity', ctypes.c_size_t),
            ('PriorityClass', wt.DWORD),
            ('SchedulingClass', wt.DWORD),
        ]

    class EXTENDED_LIMIT(ctypes.Structure):
        _fields_ = [
            ('BasicLimitInformation', BASIC_LIMIT),
            ('IoInfo', IO_COUNTERS),
            ('ProcessMemoryLimit', ctypes.c_size_t),
            ('JobMemoryLimit', ctypes.c_size_t),
            ('PeakProcessMemoryUsed', ctypes.c_size_t),
            ('PeakJobMemoryUsed', ctypes.c_size_t),
        ]

    class MEMORY_USAGE(ctypes.Structure):
        _fields_ = [
            ('JobMemory', ctypes.c_ulonglong),
            ('PeakJobMemoryUsed', ctypes.c_ulonglong),
        ]

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ('dwLength', wt.DWORD), ('dwMemoryLoad', wt.DWORD),
            ('ullTotalPhys', ctypes.c_ulonglong), ('ullAvailPhys', ctypes.c_ulonglong),
            ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
            ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong),
            ('ullAvailExtendedVirtual', ctypes.c_ulonglong),
        ]

    class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [
            ('cb', wt.DWORD), ('PageFaultCount', wt.DWORD),
            ('PeakWorkingSetSize', ctypes.c_size_t), ('WorkingSetSize', ctypes.c_size_t),
            ('QuotaPeakPagedPoolUsage', ctypes.c_size_t), ('QuotaPagedPoolUsage', ctypes.c_size_t),
            ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t), ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
            ('PagefileUsage', ctypes.c_size_t), ('PeakPagefileUsage', ctypes.c_size_t),
        ]

    k32.CreateJobObjectW.restype = wt.HANDLE
    k32.CreateJobObjectW.argtypes = [wt.LPVOID, wt.LPCWSTR]
    k32.SetInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, wt.LPVOID, wt.DWORD]
    k32.QueryInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, wt.LPVOID, wt.DWORD, wt.LPVOID]
    k32.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
    k32.TerminateJobObject.argtypes = [wt.HANDLE, wt.UINT]
    k32.CloseHandle.argtypes = [wt.HANDLE]
    k32.OpenProcess.restype = wt.HANDLE
    k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    k32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
    k32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MEMORYSTATUSEX)]
    k32.K32GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wt.DWORD]
    k32.SetProcessWorkingSetSizeEx.argtypes = [wt.HANDLE, ctypes.c_size_t, ctypes.c_size_t, wt.DWORD]
    k32.SetProcessWorkingSetSizeEx.restype = wt.BOOL
    ntdll.NtResumeProcess.argtypes = [wt.HANDLE]

    def mem_status() -> MEMORYSTATUSEX:
        m = MEMORYSTATUSEX()
        m.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        k32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m

    def pid_alive(pid: int) -> bool:
        h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return False
        code = wt.DWORD()
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        return bool(ok) and code.value == STILL_ACTIVE

    class Job:
        def __init__(self, mem_limit_mb: int):
            self.h = k32.CreateJobObjectW(None, None)
            if not self.h:
                raise OSError(ctypes.get_last_error(), 'CreateJobObject failed')
            info = EXTENDED_LIMIT()
            info.BasicLimitInformation.LimitFlags = (
                JOB_OBJECT_LIMIT_JOB_MEMORY
                | JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                | JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION
                | JOB_OBJECT_LIMIT_PRIORITY_CLASS
            )
            info.BasicLimitInformation.PriorityClass = BELOW_NORMAL_PRIORITY_CLASS
            info.JobMemoryLimit = mem_limit_mb * MB
            if not k32.SetInformationJobObject(
                self.h, JobObjectExtendedLimitInformation,
                ctypes.byref(info), ctypes.sizeof(info),
            ):
                raise OSError(ctypes.get_last_error(), 'SetInformationJobObject failed')

        def assign(self, proc_handle: int) -> None:
            if not k32.AssignProcessToJobObject(self.h, proc_handle):
                raise OSError(ctypes.get_last_error(), 'AssignProcessToJobObject failed')

        def peak_mb(self) -> int:
            info = EXTENDED_LIMIT()
            k32.QueryInformationJobObject(
                self.h, JobObjectExtendedLimitInformation,
                ctypes.byref(info), ctypes.sizeof(info), None,
            )
            return info.PeakJobMemoryUsed // MB

        def current_mb(self) -> int | None:
            info = MEMORY_USAGE()
            if k32.QueryInformationJobObject(
                self.h, JobObjectMemoryUsageInformation,
                ctypes.byref(info), ctypes.sizeof(info), None,
            ):
                return info.JobMemory // MB
            return None

        def working_set_mb(self) -> tuple[int, int]:
            """Return (current_total_ws_mb, peak_total_ws_mb) across processes in the Job."""
            class PIDLIST(ctypes.Structure):
                _fields_ = [
                    ('Assigned', wt.DWORD),
                    ('InList', wt.DWORD),
                    ('Ids', ctypes.c_size_t * 64),
                ]
            pl = PIDLIST()
            if not k32.QueryInformationJobObject(
                self.h, JobObjectBasicProcessIdList,
                ctypes.byref(pl), ctypes.sizeof(pl), None,
            ):
                return 0, 0
            cur = peak = 0
            for pid in pl.Ids[:pl.InList]:
                h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, int(pid))
                if not h:
                    continue
                c = PROCESS_MEMORY_COUNTERS()
                c.cb = ctypes.sizeof(c)
                if k32.K32GetProcessMemoryInfo(h, ctypes.byref(c), c.cb):
                    cur += c.WorkingSetSize
                    peak += c.PeakWorkingSetSize
                k32.CloseHandle(h)
            return cur // MB, peak // MB

        def kill(self, code: int) -> None:
            k32.TerminateJobObject(self.h, code)

        def close(self) -> None:
            if self.h:
                k32.CloseHandle(self.h)  # KILL_ON_JOB_CLOSE cleans up child processes
                self.h = None


# ------------------------------------------------------- auto-discovery ----
def discover_lake(override: str | None = None) -> str:
    """Locate `lake` executable via CLI arg -> LAKE_BIN env -> PATH -> ~/.elan/bin."""
    candidates: list[str] = []
    if override:
        candidates.append(override)
    env_bin = os.environ.get('LAKE_BIN')
    if env_bin:
        candidates.append(env_bin)
    found = shutil.which('lake')
    if found:
        candidates.append(found)
    exe_name = 'lake.exe' if IS_WINDOWS else 'lake'
    candidates.append(str(Path.home() / '.elan' / 'bin' / exe_name))
    for c in candidates:
        if c and Path(c).is_file():
            return str(Path(c).resolve())
    raise FileNotFoundError(
        'Cannot locate `lake` executable. Install elan, add ~/.elan/bin to PATH, '
        'set LAKE_BIN, or pass --lake <path>.'
    )


def discover_project_root(src: Path, override: str | None = None) -> Path:
    """Locate Lean project root by walking up from `src` (then CWD) for lakefile/lean-toolchain."""
    if override:
        p = Path(override).resolve()
        if not p.is_dir():
            raise FileNotFoundError(f'Project directory does not exist: {p}')
        return p
    for start in (src.parent.resolve(), Path.cwd().resolve()):
        for cur in (start, *start.parents):
            if any((cur / name).is_file() for name in ('lakefile.toml', 'lakefile.lean')):
                return cur
    for start in (src.parent.resolve(), Path.cwd().resolve()):
        for cur in (start, *start.parents):
            if (cur / 'lean-toolchain').is_file():
                return cur
    raise FileNotFoundError(
        f'Cannot auto-detect Lean project root (lakefile.toml / lakefile.lean / lean-toolchain) '
        f'above {src.parent} or CWD. Pass --project <lean-project-dir>.'
    )


# ----------------------------------------------------------- lake env ------
def project_env_sig(project: Path) -> str:
    parts = [str(project.resolve()).lower()]
    for name in ENV_SENTINEL_FILES:
        p = project / name
        if p.is_file():
            st = p.stat()
            parts.append(f'{name}:{st.st_size}:{st.st_mtime_ns}')
    return hashlib.sha256('|'.join(parts).encode()).hexdigest()[:16]


def load_direct_lean_env(
    lake_bin: str, project: Path, refresh: bool,
) -> tuple[str, dict[str, str], str, bool]:
    """Cache `lake env` output and return (lean_exe, env_dict, sig, cache_hit).

    On Windows, `lake env lean` leaves `lake.exe` (~444 MB WS / ~963 MB commit) parked in
    memory waiting for `lean.exe`. Launching `lean.exe` directly avoids that overhead.
    """
    sig = project_env_sig(project)
    cache = TEMP_DIR / f'safe_lean_env_{sig}.json'
    if not refresh and cache.is_file():
        try:
            data = json.loads(cache.read_text(encoding='utf-8'))
            lean_exe = data.get('LEAN', '')
            if lean_exe and Path(lean_exe).is_file() and 'env' in data:
                merged = os.environ.copy()
                merged.update(data['env'])
                return lean_exe, merged, sig, True
        except (OSError, json.JSONDecodeError):
            pass

    probe = [
        lake_bin, 'env', sys.executable, '-c',
        'import json, os; print(json.dumps({k: v for k, v in os.environ.items() '
        'if k.upper().startswith(("LEAN", "LAKE", "ELAN")) or k.upper() == "PATH"}))',
    ]
    r = subprocess.run(
        probe, cwd=str(project), capture_output=True, text=True,
        encoding='utf-8', errors='replace', timeout=120,
    )
    if r.returncode != 0:
        raise RuntimeError(f'lake env failed (rc={r.returncode}): {r.stderr.strip()[:300]}')
    env_delta = json.loads(r.stdout.strip().splitlines()[-1])
    lean_exe = env_delta.get('LEAN') or ''
    if not lean_exe or not Path(lean_exe).is_file():
        raise RuntimeError(f'LEAN executable not found in lake env: {lean_exe!r}')
    try:
        tmp = cache.with_suffix('.tmp')
        tmp.write_text(json.dumps({'LEAN': lean_exe, 'env': env_delta}, ensure_ascii=False),
                       encoding='utf-8')
        os.replace(tmp, cache)
    except OSError:
        pass
    merged = os.environ.copy()
    merged.update(env_delta)
    return lean_exe, merged, sig, False


# ----------------------------------------------------------- snapshot ------
IMPORT_LINE = re.compile(
    r'^\s*(?:module|prelude|public\s+import|private\s+import|meta\s+import|import\s+\S+).*$'
)


def extract_header_hash(text: str, env_sig: str, lean_opts: list[str]) -> str:
    """Hash top-of-file import header + env signature + lean options for snapshot invalidation."""
    hdr: list[str] = []
    block_depth = 0
    for raw in text.splitlines():
        s = raw.strip()
        if block_depth > 0:
            block_depth += s.count('/-') - s.count('-/')
            if block_depth < 0:
                block_depth = 0
            continue
        if not s or s.startswith('--'):
            continue
        if s.startswith('/-'):
            block_depth = s.count('/-') - s.count('-/')
            if block_depth < 0:
                block_depth = 0
            continue
        if IMPORT_LINE.match(raw):
            hdr.append(s)
        else:
            break
    payload = '\n'.join(hdr) + '\n#ENV=' + env_sig + '\n#OPTS=' + ' '.join(lean_opts)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]


def snap_ready(base: Path) -> bool:
    deps = Path(f'{base}.deps')
    return base.is_file() and base.stat().st_size > 0 and deps.is_file() and deps.stat().st_size > 0


def remove_snap(base: Path) -> None:
    base.unlink(missing_ok=True)
    for sc in base.parent.glob(f'{base.name}.*'):
        sc.unlink(missing_ok=True)


def commit_snap(tmp_base: Path, dst_base: Path) -> int:
    """Atomically commit a snapshot file together with its sidecars (e.g. `.deps`)."""
    total = tmp_base.stat().st_size
    sidecars = list(tmp_base.parent.glob(f'{tmp_base.name}.*'))
    os.replace(tmp_base, dst_base)
    for sc in sidecars:
        suffix = sc.name[len(tmp_base.name):]
        total += sc.stat().st_size
        os.replace(sc, dst_base.parent / f'{dst_base.name}{suffix}')
    return total


def prune_snaps(snap_dir: Path, max_keep: int, protect: Path | None = None) -> None:
    if max_keep < 0 or not snap_dir.is_dir():
        return
    snaps = sorted(
        (p for p in snap_dir.glob('*.snap') if p != protect),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    limit = max(0, max_keep - (1 if protect and protect.exists() else 0))
    for old in snaps[limit:]:
        remove_snap(old)
        old.with_suffix('.meta.json').unlink(missing_ok=True)
        remove_snap(old.with_suffix('.tmp'))


def clean_snaps(snap_dir: Path) -> int:
    if not snap_dir.is_dir():
        print(f'[safe_lean] snapshot dir does not exist: {snap_dir}')
        return 0
    freed = count = 0
    for p in list(snap_dir.iterdir()):
        if p.is_file() and (p.suffix in ('.snap', '.deps', '.tmp') or p.name.endswith('.meta.json')):
            freed += p.stat().st_size
            p.unlink(missing_ok=True)
            count += 1
    print(f'[safe_lean] cleaned {count} file(s), freed {freed / MB:.1f} MB ({snap_dir})')
    return 0


# ------------------------------------------------------------ preflight ----
def running_lean() -> list[str]:
    out = []
    for image in ('lean.exe', 'lake.exe'):
        r = subprocess.run(
            ['tasklist', '/FI', f'IMAGENAME eq {image}', '/FO', 'CSV', '/NH'],
            capture_output=True, text=True, errors='replace',
        )
        for line in r.stdout.splitlines():
            if line.lower().startswith(f'"{image}"'):
                cols = [c.strip('"') for c in line.split('","')]
                out.append(f'{cols[0]} pid={cols[1]} mem={cols[-1]}')
    return out


def take_lock() -> bool:
    for _ in range(2):
        try:
            fd = os.open(str(LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            try:
                pid = int(LOCK.read_text().strip() or 0)
            except (OSError, ValueError):
                pid = 0
            if pid and pid_alive(pid):
                print(f'[safe_lean] REJECT: another safe_lean (pid={pid}) is already running.')
                return False
            LOCK.unlink(missing_ok=True)  # stale lock
    return False


def release_lock() -> None:
    try:
        if LOCK.read_text().strip() == str(os.getpid()):
            LOCK.unlink()
    except OSError:
        pass


BAD_SRC_OPTS = re.compile(r'^\s*set_option\s+(diagnostics|trace\.|profiler)\b', re.M)
BAD_CLI_OPTS = re.compile(r'^(?:-D)?(diagnostics|trace\.|profiler)(=true)?$', re.I)

# ------------------------------------------------------------- summary -----
MSG = re.compile(
    r'^(?P<file>.*?\.lean):(?P<line>\d+):(?P<col>\d+): '
    r'(?P<kind>error|warning)(?:\([^)]*\))?: (?P<msg>.*)$'
)


def summarize(log_lines: list[str], max_items: int = 40, rc: int = 0) -> str:
    """Compress raw Lean compiler output into a compact, LLM-friendly diagnostic summary."""
    items = []
    for ln in log_lines:
        m = MSG.match(ln)
        if m:
            items.append((m['kind'], int(m['line']), int(m['col']), m['msg'].strip()))
    errs = [i for i in items if i[0] == 'error']
    warns = [i for i in items if i[0] == 'warning']
    tmo = [i for i in errs if 'timeout' in i[3].lower() or 'heartbeats' in i[3].lower()]
    out = [f'errors={len(errs)} (timeouts={len(tmo)}) warnings={len(warns)}']
    for _, line, col, msg in sorted(errs, key=lambda x: (x[1], x[2]))[:max_items]:
        out.append(f'  E {line}:{col} {msg[:160]}')
    if len(errs) > max_items:
        out.append(f'  ... {len(errs) - max_items} more error(s), see full log')
    if rc != 0 and not errs:
        raw = [ln.strip() for ln in log_lines if ln.strip() and not ln.startswith('[safe_lean]')]
        for ln in raw[:8]:
            out.append(f'  ! {ln[:160]}')
    for _, line, col, msg in sorted(warns, key=lambda x: (x[1], x[2]))[:10]:
        out.append(f'  W {line}:{col} {msg[:120]}')
    if len(warns) > 10:
        out.append(f'  ... {len(warns) - 10} more warning(s), see full log')
    return '\n'.join(out)


# ---------------------------------------------------------------- main -----
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description='Safe, memory-bounded single-file Lean 4 compiler (Windows low-RAM guard + log summary)'
    )
    ap.add_argument('file', nargs='?', help='Target .lean source file')
    ap.add_argument('--project', help='Lean project root (auto-detected from lakefile / lean-toolchain)')
    ap.add_argument('--lake', help='Explicit path to lake executable (default: LAKE_BIN / PATH / ~/.elan/bin)')
    ap.add_argument('--log', help='Log output path (default: <file>_<HHMM>.log next to source)')
    ap.add_argument('--mem-mb', type=int, default=12000,
                    help='Hard commit-memory limit for Job Object in MB (default: 12000)')
    ap.add_argument('--max-ws-mb', type=int, default=0,
                    help='Hard physical WorkingSet cap in MB: 0=auto (avail-800MB), -1=unlimited')
    ap.add_argument('--threads', type=int, default=2, help='lean -j thread count (default: 2)')
    ap.add_argument('--heartbeats', type=int, default=200000,
                    help='maxHeartbeats passed via -D (default: 200000)')
    ap.add_argument('--timeout', type=int, default=900, help='Wall-clock timeout in seconds (default: 900)')
    ap.add_argument('--min-avail-mb', type=int, default=250,
                    help='Kill lean if free physical RAM stays below this MB for --grace sec (default: 250)')
    ap.add_argument('--min-commit-mb', type=int, default=2500,
                    help='Kill lean if free system commit stays below this MB for --grace sec (default: 2500)')
    ap.add_argument('--grace', type=int, default=12, help='Watchdog grace seconds (default: 12)')
    ap.add_argument('--min-start-mb', type=int, default=1000,
                    help='Minimum free physical RAM MB required before starting (default: 1000)')
    ap.add_argument('--monitor', type=int, default=30,
                    help='Heartbeat monitor print interval in seconds (default: 30, 0=off)')
    ap.add_argument('--max-items', type=int, default=40, help='Max errors printed in summary (default: 40)')
    ap.add_argument('--incr', choices=('off', 'header', 'full'), default='off',
                    help='Incremental snapshot mode: off (default/final verify) | header | full')
    ap.add_argument('--no-save', action='store_true',
                    help='With --incr: reuse existing snapshot without writing a new one')
    ap.add_argument('--snap-dir', default=str(DEFAULT_SNAP_DIR),
                    help=f'Snapshot directory (default: {DEFAULT_SNAP_DIR})')
    ap.add_argument('--max-snaps', type=int, default=3, help='Max snapshots retained (default: 3)')
    ap.add_argument('--clean-snaps', action='store_true', help='Clean snapshot directory and exit')
    ap.add_argument('--summarize-log', metavar='LOG_PATH',
                    help='Cross-platform: summarize an existing Lean log file and exit')
    ap.add_argument('--refresh-env', action='store_true', help='Force refresh of cached lake env')
    ap.add_argument('--via-lake', action='store_true',
                    help='Fallback to `lake env lean` (uses ~1 GB more commit memory on Windows)')
    ap.add_argument('--allow-diagnostics', action='store_true',
                    help='Allow diagnostics/trace/profiler options')
    ap.add_argument('--no-base-opts', action='store_true',
                    help='Do not inject default strict options (autoImplicit=false, etc.)')
    ap.add_argument('extra', nargs='*', help='Extra arguments forwarded to lean (place after --)')
    return ap


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace', line_buffering=True)
    ap = build_parser()
    a = ap.parse_args(argv)

    if a.summarize_log:
        lp = Path(a.summarize_log)
        if not lp.is_file():
            print(f'[safe_lean] REJECT: log file not found: {lp}')
            return 3
        raw_lines = lp.read_text(encoding='utf-8', errors='replace').splitlines()
        summary = summarize(raw_lines, max_items=a.max_items, rc=0)
        print(summary)
        return 0

    snap_dir = Path(a.snap_dir)
    if a.clean_snaps:
        return clean_snaps(snap_dir)

    if not a.file:
        ap.error('Provide a target .lean file (or use --clean-snaps / --summarize-log)')

    if not IS_WINDOWS:
        print(
            '[safe_lean] REJECT: Win32 Job Object / WorkingSet guard requires Windows. '
            'On Linux/macOS, use `lake env lean` directly (e.g. with systemd-run / ulimit) '
            'and pipe logs to `safe_lean.py --summarize-log <log>`.'
        )
        return 3

    src = Path(a.file).resolve()
    if not src.is_file():
        print(f'[safe_lean] REJECT: file not found: {src}')
        return 3

    try:
        lake_bin = discover_lake(a.lake)
        project = discover_project_root(src, a.project)
    except FileNotFoundError as e:
        print(f'[safe_lean] REJECT: {e}')
        return 3

    text = src.read_text(encoding='utf-8', errors='replace')
    if not a.allow_diagnostics:
        if BAD_SRC_OPTS.search(text):
            print('[safe_lean] REJECT: source contains set_option diagnostics/trace/profiler '
                  '(causes log & RAM blowup). Remove it or pass --allow-diagnostics.')
            return 3
        for tok in a.extra:
            if BAD_CLI_OPTS.match(tok.strip()):
                print(f'[safe_lean] REJECT: CLI contains heavy diagnostic option {tok!r} '
                      '(pass --allow-diagnostics to override).')
                return 3

    if a.heartbeats > 800000:
        print(f'[safe_lean] WARN: maxHeartbeats={a.heartbeats} is high; consider splitting large lemmas.')

    procs = running_lean()
    if procs:
        print('[safe_lean] REJECT: existing Lean process detected (single-compiler guard):')
        for p in procs:
            print('   ', p)
        print('    If this is an LSP worker (e.g. lean-lsp-mcp), close/stop it before compiling.')
        return 4

    m = mem_status()
    avail = m.ullAvailPhys // MB
    avail_commit = m.ullAvailPageFile // MB
    if avail < a.min_start_mb:
        print(f'[safe_lean] REJECT: free physical RAM is {avail} MB < {a.min_start_mb} MB.')
        return 3
    if avail_commit < a.min_commit_mb + 2000:
        print(f'[safe_lean] REJECT: free system commit is {avail_commit} MB '
              f'(< {a.min_commit_mb + 2000} MB). Increase pagefile if compiling Mathlib.')
        return 3

    if not take_lock():
        return 4

    base_opts = [] if a.no_base_opts else BASE_OPTS
    lean_opts = ['-j', str(a.threads), *base_opts, '-D', f'maxHeartbeats={a.heartbeats}', *a.extra]
    snap_path: Path | None = None
    snap_tmp: Path | None = None
    snap_meta: Path | None = None
    snap_loaded = False
    hdr_hash = ''

    job = Job(a.mem_mb)
    lines: list[str] = []
    kill_reason = ''
    summary = 'errors=0 (timeouts=0) warnings=0'
    t0 = time.time()
    rc = 1
    try:
        if a.via_lake:
            cmd_prefix = [lake_bin, 'env', 'lean']
            proc_env = None
            env_sig = project_env_sig(project)
            launch_mode = 'lake-env'
        else:
            lean_exe, proc_env, env_sig, hit = load_direct_lean_env(lake_bin, project, a.refresh_env)
            cmd_prefix = [lean_exe]
            launch_mode = 'direct(cached)' if hit else 'direct(refreshed)'

        incr_args: list[str] = []
        if a.incr != 'off':
            snap_dir.mkdir(parents=True, exist_ok=True)
            hdr_hash = extract_header_hash(text, env_sig, lean_opts)
            if a.incr == 'header':
                snap_path = snap_dir / f'hdr_{hdr_hash}.snap'
                snap_meta = snap_path.with_suffix('.meta.json')
                if snap_ready(snap_path):
                    incr_args.append(f'--incr-load={snap_path}')
                    snap_loaded = True
                elif not a.no_save:
                    free_mb = shutil.disk_usage(snap_dir).free // MB
                    if free_mb >= MIN_SNAP_DISK_MB:
                        snap_tmp = snap_path.with_suffix('.tmp')
                        remove_snap(snap_tmp)
                        incr_args.append(f'--incr-header-save={snap_tmp}')
                    else:
                        print(f'[safe_lean] WARN: {snap_dir} has only {free_mb} MB free; skipping snapshot save.')
            else:  # full
                fkey = hashlib.sha256(str(src).lower().encode('utf-8')).hexdigest()[:12]
                snap_path = snap_dir / f'full_{src.stem}_{fkey}.snap'
                snap_meta = snap_path.with_suffix('.meta.json')
                valid_old = False
                if snap_ready(snap_path) and snap_meta.is_file():
                    try:
                        meta = json.loads(snap_meta.read_text(encoding='utf-8'))
                        valid_old = (meta.get('hdr_hash') == hdr_hash)
                    except (OSError, json.JSONDecodeError):
                        valid_old = False
                if valid_old:
                    incr_args.append(f'--incr-load={snap_path}')
                    snap_loaded = True
                if not a.no_save:
                    free_mb = shutil.disk_usage(snap_dir).free // MB
                    if free_mb >= MIN_SNAP_DISK_MB:
                        snap_tmp = snap_path.with_suffix('.tmp')
                        remove_snap(snap_tmp)
                        incr_args.append(f'--incr-save={snap_tmp}')
                    else:
                        print(f'[safe_lean] WARN: {snap_dir} has only {free_mb} MB free; skipping snapshot save.')

        log_path = Path(a.log) if a.log else src.with_name(f'{src.stem}_{dt.datetime.now():%H%M}.log')
        log_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [*cmd_prefix, *lean_opts, *incr_args, str(src)]

        with open(log_path, 'w', encoding='utf-8', newline='\n') as log:
            def note(s: str) -> None:
                log.write(s + '\n')
                log.flush()
                print(s)

            ws_cap_mb = 0
            if not a.via_lake and a.max_ws_mb >= 0:
                ws_cap_mb = a.max_ws_mb if a.max_ws_mb > 0 else max(1200, min(4200, avail - 800))

            note(f'[safe_lean] start {dt.datetime.now():%Y-%m-%d %H:%M:%S} file={src} project={project}')
            note(
                f'[safe_lean] mode={launch_mode} incr={a.incr}'
                + ('(hit)' if snap_loaded else '(miss)' if a.incr != 'off' else '')
                + f' commit_cap={a.mem_mb}MB ws_cap={ws_cap_mb or "off"}MB'
                + f' threads={a.threads} heartbeats={a.heartbeats} '
                + f'timeout={a.timeout}s avail={avail}MB avail_commit={avail_commit}MB'
            )
            if snap_loaded:
                note('[safe_lean] NOTE: incremental snapshot used (EXPERIMENTAL) — '
                     'run final verification WITHOUT --incr!')

            proc = subprocess.Popen(
                cmd, cwd=str(project), env=proc_env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                creationflags=CREATE_SUSPENDED,
            )
            job.assign(int(proc._handle))  # assign before resuming so children inherit Job
            if ws_cap_mb > 0:
                ok_ws = k32.SetProcessWorkingSetSizeEx(
                    int(proc._handle), 4 * MB, ws_cap_mb * MB,
                    QUOTA_LIMITS_HARDWS_MIN_DISABLE | QUOTA_LIMITS_HARDWS_MAX_ENABLE,
                )
                if not ok_ws:
                    note(f'[safe_lean] WARN: failed to set ws_cap={ws_cap_mb}MB '
                         f'(winerr={ctypes.get_last_error()})')
            ntdll.NtResumeProcess(int(proc._handle))

            def pump() -> None:
                assert proc.stdout is not None
                for raw in proc.stdout:
                    s = raw.decode('utf-8', errors='replace').rstrip('\r\n')
                    lines.append(s)
                    log.write(s + '\n')
                    log.flush()

            reader = threading.Thread(target=pump, daemon=True)
            reader.start()

            low_phys_since = None
            low_commit_since = None
            last_mon = t0
            ws_peak = 0
            avail_min = avail
            while proc.poll() is None:
                time.sleep(1)
                now = time.time()
                ms = mem_status()
                av = ms.ullAvailPhys // MB
                avc = ms.ullAvailPageFile // MB
                avail_min = min(avail_min, av)
                if av < a.min_avail_mb:
                    low_phys_since = low_phys_since or now
                    if now - low_phys_since >= a.grace:
                        kill_reason = f'free physical RAM {av}MB < {a.min_avail_mb}MB for {a.grace}s'
                        job.kill(137)
                        break
                else:
                    low_phys_since = None
                if avc < a.min_commit_mb:
                    low_commit_since = low_commit_since or now
                    if now - low_commit_since >= a.grace:
                        kill_reason = f'free system commit {avc}MB < {a.min_commit_mb}MB for {a.grace}s'
                        job.kill(137)
                        break
                else:
                    low_commit_since = None
                if now - t0 > a.timeout:
                    kill_reason = f'wall-clock timeout {a.timeout}s exceeded'
                    job.kill(124)
                    break
                if a.monitor and now - last_mon >= a.monitor:
                    last_mon = now
                    cur = job.current_mb()
                    ws, wsp = job.working_set_mb()
                    ws_peak = max(ws_peak, ws, wsp)
                    note(
                        f'[safe_lean] t={int(now - t0)}s commit={cur}MB commit_peak={job.peak_mb()}MB '
                        f'ws={ws}MB avail={av}MB avail_commit={avc}MB'
                    )

            proc.wait()
            reader.join(timeout=10)
            elapsed = int(time.time() - t0)
            peak = job.peak_mb()
            ws_end, wsp_end = job.working_set_mb()
            ws_peak = max(ws_peak, ws_end, wsp_end)
            rc = proc.returncode
            if not kill_reason and peak >= a.mem_mb - 64 and rc not in (0, 1):
                kill_reason = f'hit Job commit memory cap {a.mem_mb}MB'
                rc = 137
            if kill_reason:
                rc = 124 if 'timeout' in kill_reason else 137

            snap_msg = ''
            if snap_tmp is not None and snap_path is not None and snap_meta is not None:
                if not kill_reason and rc in (0, 1) and snap_ready(snap_tmp):
                    sz_mb = commit_snap(snap_tmp, snap_path) / MB
                    snap_meta.write_text(
                        json.dumps({
                            'hdr_hash': hdr_hash, 'src': str(src), 'mode': a.incr,
                            'saved_at': dt.datetime.now().isoformat(timespec='seconds'),
                        }),
                        encoding='utf-8',
                    )
                    prune_snaps(snap_dir, a.max_snaps, protect=snap_path)
                    snap_msg = f' snap_saved={sz_mb:.1f}MB'
                else:
                    remove_snap(snap_tmp)

            summary = summarize(lines, a.max_items, rc=rc)
            note(
                f'[safe_lean] end elapsed={elapsed}s commit_peak={peak}MB '
                f'ws_peak>={ws_peak}MB avail_min={avail_min}MB{snap_msg} LEAN_EXIT={rc}'
                + (f' KILLED: {kill_reason}' if kill_reason else '')
            )
    finally:
        if snap_tmp is not None:
            remove_snap(snap_tmp)
        job.close()
        release_lock()

    sum_path = log_path.with_suffix(log_path.suffix + '.summary.txt')
    sum_path.write_text(summary + '\n', encoding='utf-8')
    print(f'[safe_lean] log={log_path}')
    print(f'[safe_lean] summary={sum_path}')
    print(summary)
    return rc


if __name__ == '__main__':
    sys.exit(main())
