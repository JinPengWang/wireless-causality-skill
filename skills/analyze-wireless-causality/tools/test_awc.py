"""Comprehensive unit tests for the unified awc.py CLI facade."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import awc
from common import canonical_path, read_json, sha256, write_json
from test_report_design import fixture as make_v3_fixture, presentation as make_presentation
from write_report import render


SKILL_ROOT = Path(__file__).resolve().parent.parent
AWC_SCRIPT = Path(__file__).resolve().with_name('awc.py')


def _make_fake_skill_root(base_dir, *, version=None):
    fake_root = Path(base_dir) / 'fake_skill'
    (fake_root / 'assets').mkdir(parents=True, exist_ok=True)
    (fake_root / 'tools').mkdir(parents=True, exist_ok=True)
    shutil.copy2(SKILL_ROOT / 'assets' / 'run_manifest.template.json',
                 fake_root / 'assets' / 'run_manifest.template.json')
    shutil.copy2(SKILL_ROOT / 'assets' / 'evidence_ledger.template.json',
                 fake_root / 'assets' / 'evidence_ledger.template.json')
    if version is not None:
        (fake_root / 'VERSION').write_text(version, encoding='utf-8')
    return fake_root


def _fake_env_report(available_caps=('html', 'snapshot', 'statistics')):
    capabilities = {}
    for cap in awc.check_environment.DEPENDENCIES:
        status = 'available' if cap in available_caps else 'unavailable'
        capabilities[cap] = {
            'dependencies': {},
            'missing_dependencies': [] if status == 'available' else ['missing_pkg'],
            'status': status,
            'scope': 'Synthetic test environment',
        }
    return {
        'executable': sys.executable,
        'prefix': sys.prefix,
        'python': sys.version,
        'python_minimum': '3.9',
        'python_supported': True,
        'conda_environment': None,
        'packages': {'numpy': '1.26.4', 'openpyxl': None},
        'capabilities': capabilities,
    }


def _run_cli_in_proc(argv):
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = awc.main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


class DoctorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = canonical_path(self.tmp.name)

    def test_doctor_clean_tree_reports_version_and_writes_output(self):
        fake_root = _make_fake_skill_root(self.root, version='2.4.1\n')
        out_path = self.root / 'doctor.json'
        with patch.object(awc.check_environment, 'inspect_environment', return_value=_fake_env_report(('html', 'statistics'))):
            report, code = awc.doctor(require=('html', 'statistics'), output=out_path, skill_root=fake_root)
        self.assertEqual(code, 0)
        self.assertEqual(report['skill_version'], '2.4.1')
        self.assertEqual(report['source_tree_hygiene'], {'status': 'clean', 'findings': []})
        self.assertEqual(report['requested_capabilities'], ['html', 'statistics'])
        self.assertEqual(report['missing_capabilities'], [])
        self.assertTrue(out_path.is_file())
        self.assertEqual(read_json(out_path)['skill_version'], '2.4.1')

    def test_doctor_hygiene_warnings_still_exit_zero_when_requirements_met(self):
        fake_root = _make_fake_skill_root(self.root)
        (fake_root / 'logs').mkdir()
        (fake_root / 'logs' / 'stale.json').write_text('{}', encoding='utf-8')
        (fake_root / 'results').mkdir()
        (fake_root / '__pycache__').mkdir()
        (fake_root / 'tools' / 'runs').mkdir(parents=True)
        (fake_root / 'tools' / '__pycache__').mkdir(parents=True)

        with patch.object(awc.check_environment, 'inspect_environment', return_value=_fake_env_report(('html',))):
            report, code = awc.doctor(require=('html',), skill_root=fake_root)

        self.assertEqual(code, 0)
        self.assertIsNone(report['skill_version'])
        hygiene = report['source_tree_hygiene']
        self.assertEqual(hygiene['status'], 'warning')
        found_paths = {item['path'] for item in hygiene['findings']}
        self.assertEqual(found_paths, {'logs', 'results', '__pycache__', 'tools/runs', 'tools/__pycache__'})

    def test_doctor_missing_capability_exits_one(self):
        fake_root = _make_fake_skill_root(self.root, version='1.0.0')
        with patch.object(awc, 'SKILL_ROOT', fake_root), \
                patch.object(awc.check_environment, 'inspect_environment', return_value=_fake_env_report(('html',))):
            code, out, err = _run_cli_in_proc(['doctor', '--require', 'html', '--require', 'workbook'])
        self.assertEqual(code, 1)
        self.assertEqual(err, '')
        payload = json.loads(out)
        self.assertEqual(payload['requested_capabilities'], ['html', 'workbook'])
        self.assertEqual(payload['missing_capabilities'], ['workbook'])

    def test_doctor_permission_error_is_caught_safely_without_failing(self):
        fake_root = _make_fake_skill_root(self.root)
        logs_dir = fake_root / 'logs'
        logs_dir.mkdir()
        real_iterdir = Path.iterdir

        def restricted_iterdir(path_self):
            if canonical_path(path_self) == canonical_path(logs_dir):
                raise PermissionError('Simulated ACL restriction on logs')
            return real_iterdir(path_self)

        with patch.object(Path, 'iterdir', new=restricted_iterdir), \
                patch.object(awc.check_environment, 'inspect_environment', return_value=_fake_env_report(('html',))):
            report, code = awc.doctor(require=('html',), skill_root=fake_root)

        self.assertEqual(code, 0)
        hygiene = report['source_tree_hygiene']
        self.assertEqual(hygiene['status'], 'warning')
        self.assertTrue(any(f['path'] == 'logs' and 'PermissionError' in f['detail'] for f in hygiene['findings']))

    def test_doctor_top_level_permission_error_handled_safely(self):
        fake_root = _make_fake_skill_root(self.root)
        real_iterdir = Path.iterdir

        def blocked_root_iterdir(path_self):
            if canonical_path(path_self) == canonical_path(fake_root):
                raise PermissionError('Simulated root denial')
            return real_iterdir(path_self)

        with patch.object(Path, 'iterdir', new=blocked_root_iterdir):
            hygiene = awc.inspect_source_tree_hygiene(fake_root)
        self.assertEqual(hygiene['status'], 'warning')
        self.assertTrue(any(f['kind'] == 'access_error' and f['path'] == '.' for f in hygiene['findings']))

    def test_doctor_subprocess_invocation_from_external_cwd(self):
        completed = subprocess.run(
            [sys.executable, '-B', str(AWC_SCRIPT), 'doctor', '--require', 'html', 'snapshot'],
            cwd=str(self.root),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, msg=completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertIn('source_tree_hygiene', payload)
        self.assertIn(payload['source_tree_hygiene']['status'], {'clean', 'warning'})
        self.assertIn('skill_version', payload)
        self.assertEqual(payload['missing_capabilities'], [])


class InitRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = canonical_path(self.tmp.name)

    def test_init_run_creates_workspace_and_populates_manifest(self):
        run_dir = self.root / 'fresh_run'
        input_root = self.root / 'raw_data'
        input_root.mkdir()
        template = read_json(SKILL_ROOT / 'assets' / 'run_manifest.template.json')

        code, out, err = _run_cli_in_proc([
            'init-run',
            '--run-dir', str(run_dir),
            '--question', 'Why did SLE throughput drop during interference?',
            '--task', 'diagnose',
            '--protocol', 'sle',
            '--language', 'zh-CN',
            '--formats', 'markdown,html,json',
            '--input-root', str(input_root),
        ])
        self.assertEqual(code, 0, msg=err)
        summary = json.loads(out)
        self.assertEqual(summary['run_root'], str(canonical_path(run_dir)))
        self.assertEqual(summary['manifest'], str(canonical_path(run_dir / 'logs' / 'run_manifest.json')))
        self.assertEqual(set(summary['directories'].keys()), {'tools', 'logs', 'results'})
        for subdir in ('tools', 'logs', 'results'):
            self.assertTrue((run_dir / subdir).is_dir())

        manifest = read_json(run_dir / 'logs' / 'run_manifest.json')
        self.assertTrue(set(template.keys()) <= set(manifest.keys()))
        self.assertEqual(manifest['question'], 'Why did SLE throughput drop during interference?')
        self.assertEqual(manifest['task'], 'diagnose')
        self.assertEqual(manifest['protocol'], 'sle')
        self.assertEqual(manifest['report_language'], 'zh-CN')
        self.assertEqual(manifest['report_formats'], ['markdown', 'html', 'json'])
        self.assertEqual(manifest['input_root'], str(canonical_path(input_root)))
        self.assertEqual(manifest['skill_root'], str(canonical_path(SKILL_ROOT)))
        self.assertEqual(manifest['runtime']['resolved_executable'], str(canonical_path(sys.executable)))
        self.assertEqual(manifest['runtime']['conda_name'], os.environ.get('CONDA_DEFAULT_ENV'))

    def test_init_run_allows_existing_empty_directory(self):
        empty_dir = self.root / 'empty_dir'
        empty_dir.mkdir()
        summary = awc.init_run(empty_dir, 'Check baseline latency')
        self.assertTrue(Path(summary['manifest']).is_file())

    def test_init_run_refuses_existing_non_empty_directory(self):
        occupied = self.root / 'occupied_run'
        occupied.mkdir()
        sentinel = occupied / 'existing.txt'
        sentinel.write_text('keep me', encoding='utf-8')

        with self.assertRaises(ValueError) as ctx:
            awc.init_run(occupied, 'Should fail')
        self.assertIn('non-empty', str(ctx.exception))
        self.assertEqual(sentinel.read_text(encoding='utf-8'), 'keep me')
        self.assertFalse((occupied / 'logs').exists())

        code, _, err = _run_cli_in_proc(['init-run', '--run-dir', str(occupied), '--question', 'Should fail'])
        self.assertEqual(code, 1)
        self.assertIn('non-empty', err)

    def test_init_run_refuses_inside_skill_root(self):
        fake_root = _make_fake_skill_root(self.root)
        for bad_target in (fake_root, fake_root / 'new_run', fake_root / 'tools' / 'runs' / 'r1'):
            with self.subTest(target=str(bad_target)):
                with self.assertRaises(ValueError) as ctx:
                    awc.init_run(bad_target, 'Unsafe run', skill_root=fake_root)
                self.assertIn('outside skill_root', str(ctx.exception))
        self.assertFalse((fake_root / 'new_run').exists())
        self.assertFalse((fake_root / 'tools' / 'runs').exists())

        # Also verify refusal against real SKILL_ROOT via CLI without touching skill tree.
        real_nested = SKILL_ROOT / 'forbidden_test_run_dir'
        code, _, err = _run_cli_in_proc(['init-run', '--run-dir', str(real_nested), '--question', 'Forbidden'])
        self.assertEqual(code, 1)
        self.assertIn('outside skill_root', err)
        self.assertFalse(real_nested.exists())

    def test_init_run_rejects_blank_question_and_invalid_formats(self):
        with self.assertRaises(ValueError):
            awc.init_run(self.root / 'bad_q', '   ')
        with self.assertRaises(ValueError):
            awc.init_run(self.root / 'bad_fmt', 'Valid question', formats='markdown,docx')


class LockHashesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = canonical_path(self.tmp.name)

    def test_lock_hashes_dry_run_output_and_in_place(self):
        f1 = self.root / 'a.json'
        f2 = self.root / 'b.csv'
        f1.write_text('{"x": 1}\n', encoding='utf-8')
        f2.write_text('t,v\n0,1\n', encoding='utf-8')
        h1, h2 = sha256(f1), sha256(f2)

        doc_path = self.root / 'bundle.json'
        doc = {
            'items': [
                {'path': 'a.json', 'sha256': None},
                {'path': 'a.json', 'sha256': ''},
                {'path': 'b.csv', 'sha256': 'REPLACE_SHA256'},
                {'path': 'b.csv', 'sha256': 'TODO_HASH'},
                {'path': 'a.json', 'sha256': 'TBD'},
                {'path': 'a.json', 'sha256': h1},
            ]
        }
        write_json(doc_path, doc)
        original_text = doc_path.read_text(encoding='utf-8')

        # Dry-run: computes hashes, writes nothing
        dry = awc.lock_hashes(doc_path)
        self.assertEqual((dry['filled'], dry['verified'], dry['updated']), (5, 1, 0))
        self.assertIsNone(dry['written'])
        self.assertEqual(doc_path.read_text(encoding='utf-8'), original_text)

        # --output writes locked copy without modifying input
        out_path = self.root / 'bundle_locked.json'
        written_out = awc.lock_hashes(doc_path, output=out_path)
        self.assertEqual((written_out['filled'], written_out['verified'], written_out['updated']), (5, 1, 0))
        self.assertEqual(written_out['written'], str(out_path))
        self.assertEqual(doc_path.read_text(encoding='utf-8'), original_text)
        locked_data = read_json(out_path)
        self.assertEqual([item['sha256'] for item in locked_data['items']], [h1, h1, h2, h2, h1, h1])

        # Re-checking locked copy verifies all 6
        verified = awc.lock_hashes(out_path)
        self.assertEqual((verified['filled'], verified['verified'], verified['updated']), (0, 6, 0))

        # --in-place updates atomically
        code, stdout_text, stderr_text = _run_cli_in_proc(['lock-hashes', '--file', str(doc_path), '--in-place'])
        self.assertEqual(code, 0, msg=stderr_text)
        cli_summary = json.loads(stdout_text)
        self.assertEqual(cli_summary['filled'], 5)
        self.assertEqual(cli_summary['verified'], 1)
        self.assertEqual(read_json(doc_path)['items'][2]['sha256'], h2)

    def test_lock_hashes_refuses_mismatch_without_update_and_preserves_file(self):
        data_file = self.root / 'series.json'
        data_file.write_text('{"v": 1}\n', encoding='utf-8')
        old_hash = sha256(data_file)
        other_file = self.root / 'other.json'
        other_file.write_text('{"v": 2}\n', encoding='utf-8')

        req_path = self.root / 'request.json'
        write_json(req_path, {
            'first': {'path': 'other.json', 'sha256': 'REPLACE_HASH'},
            'second': {'path': 'series.json', 'sha256': old_hash},
        })
        # Mutate series.json so old_hash no longer matches
        data_file.write_text('{"v": 999}\n', encoding='utf-8')
        new_hash = sha256(data_file)
        before_text = req_path.read_text(encoding='utf-8')

        with self.assertRaises(ValueError) as ctx:
            awc.lock_hashes(req_path, in_place=True, update=False)
        self.assertIn('SHA256 mismatch', str(ctx.exception))
        # Must not partially write even though 'first' was a placeholder
        self.assertEqual(req_path.read_text(encoding='utf-8'), before_text)

        # CLI exits nonzero without --update
        code, _, err = _run_cli_in_proc(['lock-hashes', '--file', str(req_path), '--in-place'])
        self.assertEqual(code, 1)
        self.assertIn('mismatch', err)

        # With --update it updates cleanly
        updated = awc.lock_hashes(req_path, in_place=True, update=True)
        self.assertEqual((updated['filled'], updated['verified'], updated['updated']), (1, 0, 1))
        self.assertEqual(read_json(req_path)['second']['sha256'], new_hash)
        updated_entry = [e for e in updated['entries'] if e['action'] == 'updated'][0]
        self.assertEqual(updated_entry['previous_sha256'], old_hash)

    def test_lock_hashes_missing_target_file_fails_clearly(self):
        doc_path = self.root / 'missing_ref.json'
        write_json(doc_path, {'artifact': {'path': 'does_not_exist.csv', 'sha256': 'REPLACE_SHA256'}})
        with self.assertRaises(ValueError) as ctx:
            awc.lock_hashes(doc_path)
        self.assertIn('does_not_exist.csv', str(ctx.exception))

    def test_lock_hashes_path_base_cwd_explicit_base_and_profile_refs(self):
        cwd_dir = self.root / 'workspace'
        req_dir = cwd_dir / 'logs'
        prof_dir = cwd_dir / 'profiles'
        req_dir.mkdir(parents=True)
        prof_dir.mkdir(parents=True)

        manual = prof_dir / 'spec.txt'
        manual.write_text('Field spec v1\n', encoding='utf-8')
        profile = prof_dir / 'sle_profile.json'
        profile.write_text('{"schema_version": 1}\n', encoding='utf-8')
        raw_table = cwd_dir / 'capture.csv'
        raw_table.write_text('t,x\n0,1\n', encoding='utf-8')

        # 1) path_base == "cwd" with nested field_profile.reference_artifacts (profile-relative)
        req = req_dir / 'window_req.json'
        write_json(req, {
            'path_base': 'cwd',
            'sources': [{
                'path': 'capture.csv',
                'sha256': 'REPLACE_HASH',
                'field_profile': {
                    'path': 'profiles/sle_profile.json',
                    'sha256': 'REPLACE_HASH',
                    'reference_artifacts': [
                        {'id': 'manual', 'path': 'spec.txt', 'sha256': 'REPLACE_HASH'}
                    ],
                },
            }],
        })
        completed = subprocess.run(
            [sys.executable, '-B', str(AWC_SCRIPT), 'lock-hashes', '--file', str(req), '--in-place'],
            cwd=str(cwd_dir),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, msg=completed.stderr)
        summary = json.loads(completed.stdout)
        self.assertEqual(summary['filled'], 3)
        locked = read_json(req)
        self.assertEqual(locked['sources'][0]['sha256'], sha256(raw_table))
        self.assertEqual(locked['sources'][0]['field_profile']['sha256'], sha256(profile))
        self.assertEqual(locked['sources'][0]['field_profile']['reference_artifacts'][0]['sha256'], sha256(manual))

        # 2) Explicit --base overrides file parent
        alt_req = self.root / 'elsewhere.json'
        write_json(alt_req, {'artifact': {'path': 'capture.csv', 'sha256': None}})
        res = awc.lock_hashes(alt_req, base=cwd_dir)
        self.assertEqual(res['filled'], 1)
        self.assertEqual(res['entries'][0]['sha256'], sha256(raw_table))

        # 3) Profile-relative ref falls back gracefully to file parent when absent beside profile
        fallback_ref = req_dir / 'fallback_manual.txt'
        fallback_ref.write_text('Fallback manual\n', encoding='utf-8')
        fb_req = req_dir / 'fallback_req.json'
        write_json(fb_req, {
            'field_profile': {
                'path': '../profiles/sle_profile.json',
                'sha256': 'REPLACE_HASH',
                'reference_artifacts': [
                    {'id': 'fb', 'path': 'fallback_manual.txt', 'sha256': 'REPLACE_HASH'}
                ],
            }
        })
        fb_res = awc.lock_hashes(fb_req, in_place=True)
        self.assertEqual(fb_res['filled'], 2)
        self.assertEqual(read_json(fb_req)['field_profile']['reference_artifacts'][0]['sha256'], sha256(fallback_ref))

    def test_lock_hashes_output_refuses_overwriting_input(self):
        target = self.root / 'x.json'
        target.write_text('{"a": 1}\n', encoding='utf-8')
        doc = self.root / 'doc.json'
        write_json(doc, {'ref': {'path': 'x.json', 'sha256': None}})
        with self.assertRaises(ValueError):
            awc.lock_hashes(doc, output=doc)
        with self.assertRaises(ValueError):
            awc.lock_hashes(doc, output=target)


class DraftLedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = canonical_path(self.tmp.name)

    def test_draft_ledger_populates_provenance_and_preserves_reasoning_placeholders(self):
        run_dir = self.root / 'sle_run'
        awc.init_run(
            run_dir,
            'Why did headset audio drop during interference?',
            task='diagnose',
            protocol='sle',
            language='zh-CN',
        )
        # Create representative run artifacts in logs/ and results/
        win_req = run_dir / 'logs' / 'window_request.json'
        pres = run_dir / 'logs' / 'result_presentation.json'
        windows = run_dir / 'logs' / 'windows.json'
        csv_out = run_dir / 'results' / 'summary.csv'
        xlsx_out = run_dir / 'results' / 'metrics.xlsx'
        ignored_txt = run_dir / 'results' / 'scratch.txt'
        write_json(win_req, {'schema_version': 1})
        write_json(pres, {'schema_version': 3})
        write_json(windows, {'windows': []})
        csv_out.write_text('run,val\nA,1\n', encoding='utf-8')
        xlsx_out.write_bytes(b'PK\x03\x04synthetic-xlsx-bytes')
        ignored_txt.write_text('ignored note', encoding='utf-8')

        ledger_out = run_dir / 'logs' / 'evidence_ledger.json'
        code, stdout_text, stderr_text = _run_cli_in_proc([
            'draft-ledger',
            '--run-dir', str(run_dir),
            '--output', str(ledger_out),
        ])
        self.assertEqual(code, 0, msg=stderr_text)
        summary = json.loads(stdout_text)
        self.assertTrue(summary['manifest_loaded'])
        self.assertEqual(summary['language'], 'zh-CN')
        self.assertEqual(summary['question'], 'Why did headset audio drop during interference?')
        self.assertEqual(summary['artifacts_count'], 6)

        template = read_json(SKILL_ROOT / 'assets' / 'evidence_ledger.template.json')
        ledger = read_json(ledger_out)
        self.assertEqual(ledger['schema_version'], 3)
        self.assertEqual(set(ledger.keys()), set(template.keys()))
        self.assertEqual(ledger['language'], 'zh-CN')
        self.assertEqual(ledger['question'], 'Why did headset audio drop during interference?')
        self.assertTrue(ledger['title'] and not ledger['title'].startswith('REPLACE_'))

        # Scientific reasoning placeholders must NEVER be fabricated
        self.assertEqual(ledger['scope'], template['scope'])
        self.assertEqual(ledger['measurement_contract'], template['measurement_contract'])
        self.assertEqual(ledger['phenomena'], template['phenomena'])
        self.assertEqual(ledger['findings'], template['findings'])
        self.assertEqual(ledger['limitations'], template['limitations'])
        self.assertEqual(ledger['claim_review'], template['claim_review'])
        self.assertEqual(ledger['numeric_claims'], template['numeric_claims'])

        # Provenance runtime and revision
        prov = ledger['provenance']
        self.assertTrue(prov['skill_revision'] and not prov['skill_revision'].startswith('REPLACE_'))
        self.assertEqual(prov['runtime']['executable'], sys.executable)
        self.assertEqual(prov['runtime']['python'], sys.version)
        self.assertIsInstance(prov['runtime']['packages'], dict)

        # Provenance artifacts: roles, relative paths from ledger.parent, exact hashes
        by_path = {a['path']: a for a in prov['artifacts']}
        expected = {
            'run_manifest.json': ('configuration', run_dir / 'logs' / 'run_manifest.json'),
            'window_request.json': ('configuration', win_req),
            'result_presentation.json': ('configuration', pres),
            'windows.json': ('source', windows),
            '../results/summary.csv': ('source', csv_out),
            '../results/metrics.xlsx': ('source', xlsx_out),
        }
        self.assertEqual(set(by_path.keys()), set(expected.keys()))
        for rel_path, (role, real_file) in expected.items():
            self.assertEqual(by_path[rel_path]['role'], role)
            self.assertEqual(by_path[rel_path]['sha256'], sha256(real_file))
            self.assertEqual((ledger_out.parent / rel_path).resolve(), real_file.resolve())

    def test_draft_ledger_refuses_to_overwrite_existing_inputs(self):
        run_dir = self.root / 'protected_run'
        awc.init_run(run_dir, 'Protect inputs')
        data_file = run_dir / 'results' / 'output_data.json'
        write_json(data_file, {'metric': 42})

        for target in (run_dir / 'logs' / 'run_manifest.json', data_file):
            with self.subTest(target=target.name):
                with self.assertRaises(ValueError) as ctx:
                    awc.draft_ledger(run_dir, target)
                self.assertIn('overwrite', str(ctx.exception))
        self.assertEqual(read_json(data_file), {'metric': 42})

    def test_draft_ledger_overrides_and_revision_fallbacks(self):
        fake_root = _make_fake_skill_root(self.root)
        run_dir = self.root / 'no_manifest_run'
        (run_dir / 'logs').mkdir(parents=True)
        out_path = run_dir / 'logs' / 'draft.json'

        failed_git = subprocess.CompletedProcess(['git'], 128, stdout='', stderr='not a git repo')
        with patch.object(awc.subprocess, 'run', return_value=failed_git):
            summary = awc.draft_ledger(
                run_dir,
                out_path,
                title='Custom Engineering Title',
                question='Custom Question?',
                language='en',
                skill_root=fake_root,
            )
        self.assertFalse(summary['manifest_loaded'])
        self.assertEqual(summary['skill_revision'], 'local-tree')
        ledger = read_json(out_path)
        self.assertEqual(ledger['title'], 'Custom Engineering Title')
        self.assertEqual(ledger['question'], 'Custom Question?')
        self.assertEqual(ledger['language'], 'en')
        self.assertEqual(ledger['provenance']['skill_revision'], 'local-tree')

        # With VERSION + git commit
        (fake_root / 'VERSION').write_text('3.1.0\n', encoding='utf-8')
        ok_git = subprocess.CompletedProcess(['git'], 0, stdout='abc1234\n', stderr='')
        out_path_2 = run_dir / 'draft2.json'
        with patch.object(awc.subprocess, 'run', return_value=ok_git):
            summary2 = awc.draft_ledger(run_dir, out_path_2, skill_root=fake_root)
        self.assertEqual(summary2['skill_revision'], '3.1.0+abc1234')

    def test_draft_ledger_output_in_results_dir_uses_relative_paths(self):
        run_dir = self.root / 'rel_run'
        awc.init_run(run_dir, 'Check relative paths from results/')
        csv_file = run_dir / 'results' / 'summary.csv'
        csv_file.write_text('k,v\na,1\n', encoding='utf-8')
        out_ledger = run_dir / 'results' / 'evidence_ledger.json'
        awc.draft_ledger(run_dir, out_ledger)
        ledger = read_json(out_ledger)
        paths = {a['path']: a['role'] for a in ledger['provenance']['artifacts']}
        self.assertEqual(paths, {'../logs/run_manifest.json': 'configuration', 'summary.csv': 'source'})
        for rel in paths:
            self.assertTrue((out_ledger.parent / rel).resolve().is_file())


class VerifyAllTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = canonical_path(self.tmp.name)

    def _build_full_report_bundle(self, *, presentation_v3=False):
        report = make_v3_fixture(self.root)
        svg = self.root / 'phase.svg'
        svg.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="80">'
            '<text x="4" y="30">Synthetic 12.125</text></svg>',
            encoding='utf-8',
        )
        report['phenomena'][0]['figures'] = [{
            'id': 'phase',
            'path': svg.name,
            'sha256': sha256(svg),
            'caption': 'Synthetic phase distribution.',
        }]
        ledger_path = self.root / 'ledger.json'
        write_json(ledger_path, report)

        if presentation_v3:
            pres = {
                'schema_version': 3,
                'language': 'en',
                'claim_index': 'sidecar',
                'summary': 'Synthetic measurements establish descriptive differences only.',
                'sections': [{
                    'id': 'delivery-summary',
                    'title': 'Observed delivery comparison',
                    'item_ids': ['P1'],
                    'result': 'Runs A, B, and C show distinct observed synthetic delivery values.',
                    'limitations': 'No randomized intervention or independent replication.',
                    'next_step': 'Run a controlled paired intervention if causal estimation is needed.',
                    'evidence': [{'item_id': 'P1', 'evidence_index': 0}],
                    'figure_ids': ['phase'],
                    'table_ids': ['T1'],
                    'claim_ids': ['C1', 'C2', 'C3'],
                }],
                'readings': {
                    'figure:phase': 'The first synthetic phase has the lower observed value.',
                    'table:T1': 'Rows A and B differ in observed delivery; row C is near zero.',
                },
                'tables': make_presentation()['tables'],
            }
        else:
            pres = make_presentation()
            pres.update(schema_version=2, readings={
                'figure:phase': 'The first synthetic phase has the lower observed value.',
                'table:T1': 'Rows A and B differ in observed delivery; row C is near zero.',
            })

        pres_path = self.root / 'presentation.json'
        write_json(pres_path, pres)

        theme_path = self.root / 'theme_override.json'
        write_json(theme_path, {'accent_color': '#1d4ed8'})

        html_path = self.root / 'report.html'
        render(report, self.root, html_path, ledger_path, pres, 'html', theme_path=theme_path)
        audit_path = self.root / 'report.audit.json'
        return {
            'ledger': ledger_path,
            'presentation': pres_path,
            'html': html_path,
            'audit': audit_path,
            'theme': theme_path,
        }

    def test_verify_all_valid_v3_ledger_only_passes_with_exit_zero(self):
        report = make_v3_fixture(self.root)
        ledger_path = self.root / 'ledger.json'
        write_json(ledger_path, report)
        summary_out = self.root / 'verify_summary.json'

        code, stdout_text, stderr_text = _run_cli_in_proc([
            'verify-all',
            '--ledger', str(ledger_path),
            '--output', str(summary_out),
        ])
        self.assertEqual(code, 0, msg=stderr_text)
        summary = json.loads(stdout_text)
        self.assertEqual(summary['overall_status'], 'passed')
        self.assertEqual(summary['ledger']['status'], 'passed')
        self.assertEqual(summary['numerical_checks']['status'], 'passed')
        self.assertEqual(summary['numerical_checks']['claim_count'], 3)
        self.assertEqual(summary['numerical_checks']['passed_count'], 3)
        self.assertEqual(summary['layout']['status'], 'not_requested')
        self.assertEqual(summary['reader_edition']['status'], 'not_requested')
        self.assertTrue(summary_out.is_file())
        saved = read_json(summary_out)
        self.assertEqual(saved['overall_status'], 'passed')
        self.assertIn('details', saved['numerical_checks'])

    def test_verify_all_end_to_end_v3_ledger_html_audit_static_only_returns_partial_exit_two(self):
        bundle = self._build_full_report_bundle(presentation_v3=True)
        out_path = self.root / 'e2e_summary.json'

        completed = subprocess.run(
            [
                sys.executable, '-B', str(AWC_SCRIPT), 'verify-all',
                '--ledger', str(bundle['ledger']),
                '--presentation', str(bundle['presentation']),
                '--html', str(bundle['html']),
                '--audit', str(bundle['audit']),
                '--theme', str(bundle['theme']),
                '--static-only',
                '--output', str(out_path),
            ],
            cwd=str(self.root),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 2, msg=completed.stderr + completed.stdout)
        summary = json.loads(completed.stdout)
        self.assertEqual(summary['overall_status'], 'partial')
        self.assertEqual(summary['ledger']['status'], 'passed')
        self.assertEqual(summary['numerical_checks']['status'], 'passed')
        self.assertEqual(summary['layout']['status'], 'partial')
        self.assertEqual(summary['layout']['static_status'], 'passed')
        self.assertEqual(summary['layout']['browser_status'], 'not_checked')
        self.assertEqual(summary['reader_edition']['status'], 'passed')
        self.assertEqual(summary['reader_edition']['failed_checks'], [])
        self.assertTrue(out_path.is_file())

    def test_verify_all_end_to_end_passes_exit_zero_when_browser_layout_passes(self):
        bundle = self._build_full_report_bundle(presentation_v3=False)
        fake_layout = {
            'automatic_status': 'passed',
            'html': str(bundle['html']),
            'static': {'status': 'passed', 'errors': [], 'warnings': []},
            'browser': {'status': 'passed', 'screens': []},
            'input_integrity': {'status': 'unchanged', 'changed_paths': []},
        }
        with patch.object(awc.check_report_layout, 'check', return_value=fake_layout) as mock_layout:
            summary, code = awc.verify_all(
                bundle['ledger'],
                presentation=bundle['presentation'],
                html=bundle['html'],
                audit=bundle['audit'],
                theme=bundle['theme'],
                static_only=False,
            )
        self.assertEqual(code, 0)
        self.assertEqual(summary['overall_status'], 'passed')
        self.assertEqual(summary['layout']['status'], 'passed')
        self.assertEqual(summary['reader_edition']['status'], 'passed')
        mock_layout.assert_called_once()
        self.assertTrue(mock_layout.call_args.kwargs['use_browser'])

    def test_verify_all_invalid_ledger_fails_exit_one(self):
        # 1) Draft ledger with REPLACE_* placeholders fails validation
        run_dir = self.root / 'draft_run'
        awc.init_run(run_dir, 'Unfinished draft')
        draft_path = run_dir / 'logs' / 'draft_ledger.json'
        awc.draft_ledger(run_dir, draft_path)

        code, out, err = _run_cli_in_proc(['verify-all', '--ledger', str(draft_path)])
        self.assertEqual(code, 1, msg=err)
        summary = json.loads(out)
        self.assertEqual(summary['overall_status'], 'failed')
        self.assertEqual(summary['ledger']['status'], 'failed')
        self.assertIn('error', summary['ledger'])

        # 2) Tampered numerical claim fails both ledger and numerical_checks
        report = make_v3_fixture(self.root / 'tampered')
        report['numeric_claims']['claims'][0]['value'] = 999.0
        bad_ledger = self.root / 'tampered' / 'bad_ledger.json'
        write_json(bad_ledger, report)
        summary2, code2 = awc.verify_all(bad_ledger)
        self.assertEqual(code2, 1)
        self.assertEqual(summary2['overall_status'], 'failed')
        self.assertEqual(summary2['ledger']['status'], 'failed')
        self.assertEqual(summary2['numerical_checks']['status'], 'failed')
        self.assertEqual(summary2['numerical_checks']['failed_count'], 1)

    def test_verify_all_tampered_html_fails_layout_and_reader(self):
        bundle = self._build_full_report_bundle(presentation_v3=False)
        original_html = bundle['html'].read_text(encoding='utf-8')
        bundle['html'].write_text(original_html + '<script>alert(1)</script>', encoding='utf-8')

        summary, code = awc.verify_all(
            bundle['ledger'],
            presentation=bundle['presentation'],
            html=bundle['html'],
            audit=bundle['audit'],
            theme=bundle['theme'],
            static_only=True,
        )
        self.assertEqual(code, 1)
        self.assertEqual(summary['overall_status'], 'failed')
        self.assertEqual(summary['layout']['status'], 'failed')
        self.assertEqual(summary['reader_edition']['status'], 'failed')
        self.assertIn('offline_structure', summary['reader_edition']['failed_checks'])

    def test_verify_all_incomplete_reader_arguments_report_partial(self):
        bundle = self._build_full_report_bundle(presentation_v3=False)
        summary, code = awc.verify_all(bundle['ledger'], presentation=bundle['presentation'])
        self.assertEqual(code, 2)
        self.assertEqual(summary['overall_status'], 'partial')
        self.assertEqual(summary['reader_edition']['status'], 'not_checked')

    def test_verify_all_refuses_output_overwriting_ledger_or_evidence(self):
        report = make_v3_fixture(self.root)
        ledger_path = self.root / 'ledger.json'
        write_json(ledger_path, report)
        measurements_path = self.root / 'measurements.json'
        before_measurements = measurements_path.read_text(encoding='utf-8')
        with self.assertRaises(ValueError):
            awc.verify_all(ledger_path, output=ledger_path)
        with self.assertRaises(ValueError):
            awc.verify_all(ledger_path, output=measurements_path)
        self.assertEqual(measurements_path.read_text(encoding='utf-8'), before_measurements)

    def test_verify_all_legacy_v2_ledger_returns_partial_exit_two(self):
        ev = self.root / 'v2_data.json'
        write_json(ev, {'metric': 1.5})
        v2 = {
            'schema_version': 2,
            'analysis_status': 'completed',
            'question': 'What was observed?',
            'scope': 'Synthetic v2 contract check.',
            'measurement_contract': 'Direct value.',
            'phenomena': [{
                'id': 'P1',
                'statement': 'Observed synthetic metric value.',
                'status': 'observed',
                'calculation': 'Direct read.',
                'evidence': [{
                    'path': ev.name,
                    'sha256': sha256(ev),
                    'locator': {'type': 'json_pointer', 'pointer': '/metric'},
                }],
                'figures': [],
                'limitations': 'Synthetic only.',
            }],
            'findings': [],
            'limitations': 'Legacy v2 has no machine-checked numerical claims.',
            'reproduce': 'Synthetic test fixture.',
        }
        v2_path = self.root / 'v2_ledger.json'
        write_json(v2_path, v2)
        summary, code = awc.verify_all(v2_path)
        self.assertEqual(code, 2)
        self.assertEqual(summary['overall_status'], 'partial')
        self.assertEqual(summary['ledger']['status'], 'passed')
        self.assertEqual(summary['numerical_checks']['status'], 'not_checked')

    def test_verify_all_qualitative_v3_ledger_zero_claims_passes_exit_zero(self):
        report = make_v3_fixture(self.root / 'qual')
        report['phenomena'][0]['claim_ids'] = []
        report['numeric_claims']['claims'] = []
        qual_path = self.root / 'qual' / 'qual_ledger.json'
        write_json(qual_path, report)
        summary, code = awc.verify_all(qual_path)
        self.assertEqual(code, 0)
        self.assertEqual(summary['overall_status'], 'passed')
        self.assertEqual(summary['numerical_checks']['status'], 'not_applicable')


if __name__ == '__main__':
    unittest.main()
