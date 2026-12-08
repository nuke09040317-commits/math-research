#!/usr/bin/env python3
"""Offline unit tests for scripts/lean_audit.py and scripts/safe_lean.py.

Pure stdlib unittest; does NOT launch `lean` or load Mathlib (runs in < 1s).
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / 'scripts'
EXAMPLES = ROOT / 'examples'
sys.path.insert(0, str(SCRIPTS))

import lean_audit  # noqa: E402
import safe_lean  # noqa: E402


class TestLeanAudit(unittest.TestCase):
    def test_clean_sample_passes(self) -> None:
        sample = EXAMPLES / 'sample_lean_audit.lean'
        findings = lean_audit.scan_source(sample, sample.read_text(encoding='utf-8'))
        self.assertEqual(findings, [])

    def test_strict_comments_catches_comment_words(self) -> None:
        sample = EXAMPLES / 'sample_lean_audit.lean'
        findings = lean_audit.scan_source(
            sample, sample.read_text(encoding='utf-8'), strict_comments=True
        )
        rules = {f.rule for f in findings}
        self.assertIn('sorry', rules)
        self.assertIn('native_decide', rules)
        self.assertIn('kernel_bypass', rules)

    def test_catches_reward_hacking_vectors(self) -> None:
        bad_src = '\n'.join([
            'theorem t1 : True := by sorry',
            'theorem t2 : True := by admit',
            'private axiom fake : False',
            'theorem t3 : 1 = 1 := by native_decide',
            'set_option debug.skipKernelTC true',
            '@[csimp] theorem bad_eq : id = id := rfl',
            'unsafe def boom : Nat := 0',
            '#eval 1 + 1',
            'macro "cheating" : tactic => `(tactic| trivial)',
            'set_option maxHeartbeats 999999 in',
            'theorem t4 : True := trivial',
        ])
        findings = lean_audit.scan_source(Path('bad.lean'), bad_src)
        by_rule = {f.rule: f for f in findings}
        for expected in (
            'sorry', 'custom_axiom', 'native_decide', 'kernel_bypass',
            'tcb_attr', 'unsafe_decl', 'compile_time_exec', 'macro_elab', 'max_heartbeats',
        ):
            self.assertIn(expected, by_rule, f'Missing expected rule: {expected}')
        self.assertEqual(by_rule['max_heartbeats'].severity, 'warn')
        self.assertEqual([f.line for f in findings if f.rule == 'sorry'], [1, 2])
        self.assertEqual(by_rule['custom_axiom'].line, 3)

    def test_strings_and_nested_comments_preserve_line_numbers(self) -> None:
        src = (
            'def s := "sorry axiom native_decide"\n'
            '/- outer /- inner sorry -/ still comment\n'
            '   unsafe axiom -/\n'
            'theorem real_gap : True := by sorry\n'
        )
        findings = lean_audit.scan_source(Path('x.lean'), src)
        self.assertEqual(len(findings), 1)
        self.assertEqual((findings[0].line, findings[0].rule), (4, 'sorry'))

    def test_parse_print_axioms(self) -> None:
        ok, axs = lean_audit.parse_print_axioms(
            "'Foo.bar' depends on axioms: [propext, Classical.choice, Quot.sound]\n"
        )
        self.assertTrue(ok)
        self.assertEqual(axs, ['propext', 'Classical.choice', 'Quot.sound'])

        ok2, axs2 = lean_audit.parse_print_axioms("'Foo.baz' does not depend on any axioms\n")
        self.assertTrue(ok2)
        self.assertEqual(axs2, [])

        ok3, axs3 = lean_audit.parse_print_axioms(
            "'Foo.bad' depends on axioms: [propext, sorryAx, Lean.ofReduceBool]\n"
        )
        self.assertTrue(ok3)
        self.assertEqual(set(axs3) - lean_audit.STANDARD_AXIOMS, {'sorryAx', 'Lean.ofReduceBool'})

    def test_cli_json_output(self) -> None:
        r = subprocess.run(
            [sys.executable, str(SCRIPTS / 'lean_audit.py'), str(EXAMPLES / 'sample_lean_audit.lean'), '--json'],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data['status'], 'PASS')
        self.assertEqual(data['errors'], 0)


class TestSafeLean(unittest.TestCase):
    def test_summarize_handles_lean436_diagnostic_tags(self) -> None:
        lines = [
            'Foo.lean:12:4: error(lean.unknownIdentifier): Unknown identifier `bar`',
            'Foo.lean:25:0: error: (deterministic) timeout at `whnf`, maximum number of heartbeats reached',
            'Foo.lean:8:2: warning: `if_pos` has been deprecated: Use `ite_eq_left` instead',
        ]
        s = safe_lean.summarize(lines, max_items=10, rc=1)
        self.assertIn('errors=2 (timeouts=1) warnings=1', s)
        self.assertIn('E 12:4 Unknown identifier', s)
        self.assertIn('E 25:0 (deterministic) timeout', s)
        self.assertIn('W 8:2 `if_pos` has been deprecated', s)

    def test_extract_header_hash_ignores_body_and_comments(self) -> None:
        src1 = '/- comment -/\nimport Mathlib.Tactic\n-- note\ntheorem a : True := trivial\n'
        src2 = 'import Mathlib.Tactic\ntheorem b : 1 = 1 := rfl\n'
        src3 = 'import Mathlib.Tactic\nimport Mathlib.Data.Nat.Prime.Basic\ntheorem b : 1 = 1 := rfl\n'
        h1 = safe_lean.extract_header_hash(src1, 'env1', ['-j', '2'])
        h2 = safe_lean.extract_header_hash(src2, 'env1', ['-j', '2'])
        h3 = safe_lean.extract_header_hash(src3, 'env1', ['-j', '2'])
        self.assertEqual(h1, h2)
        self.assertNotEqual(h1, h3)

    def test_snap_commit_moves_deps_sidecar(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            tmp = d / 'full_demo.tmp'
            tmp_deps = Path(f'{tmp}.deps')
            dst = d / 'full_demo.snap'
            tmp.write_bytes(b'snap-payload')
            tmp_deps.write_bytes(b'deps-payload')
            self.assertTrue(safe_lean.snap_ready(tmp))
            total = safe_lean.commit_snap(tmp, dst)
            self.assertEqual(total, len(b'snap-payload') + len(b'deps-payload'))
            self.assertTrue(safe_lean.snap_ready(dst))
            self.assertFalse(tmp.exists())
            self.assertFalse(tmp_deps.exists())
            safe_lean.clean_snaps(d)
            self.assertFalse(dst.exists())
            self.assertFalse(Path(f'{dst}.deps').exists())

    def test_discover_project_root(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / 'lakefile.toml').write_text('name = "demo"\n', encoding='utf-8')
            nested = root / 'Demo' / 'Sub'
            nested.mkdir(parents=True)
            src = nested / 'Foo.lean'
            src.write_text('def x := 1\n', encoding='utf-8')
            self.assertEqual(safe_lean.discover_project_root(src), root.resolve())

    def test_cli_summarize_log(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / 'sample.log'
            lp.write_text('A.lean:3:1: error: type mismatch\n', encoding='utf-8')
            r = subprocess.run(
                [sys.executable, str(SCRIPTS / 'safe_lean.py'), '--summarize-log', str(lp)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn('errors=1 (timeouts=0) warnings=0', r.stdout)

    def test_oracle_example_runs(self) -> None:
        r = subprocess.run(
            [sys.executable, str(EXAMPLES / 'oracle_diff_geometry.py')],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Hybrid filter wrong   : 0', r.stdout)


if __name__ == '__main__':
    unittest.main()
