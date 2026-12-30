"""Tests for redacted delivery snapshots (--redact-paths) and offline re-export."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from check_report_layout import inspect_html
from common import canonical_path, read_json, sha256, write_json
from snapshot_report import snapshot


SKILL = Path(__file__).resolve().parents[1]


class SnapshotRedactionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = canonical_path(self._tmp.name)
        # Embed a distinctive synthetic engineer/host directory component to catch any leak.
        self.host_marker = 'secret_engineer_99'
        self.root = self.base / self.host_marker / 'workspace with spaces'
        self.skill = self.root / 'source_skill'
        (self.skill / 'tools').mkdir(parents=True)
        for source in (SKILL / 'tools').glob('*.py'):
            shutil.copyfile(source, self.skill / 'tools' / source.name)
        shutil.copytree(SKILL / 'assets' / 'report', self.skill / 'assets' / 'report')

        self.data = self.root / 'private_data'
        self.data.mkdir(parents=True)
        write_json(self.data / 'measurements.json', {'rate': 12.5})
        write_json(self.data / 'configuration.json', {'population': 'synthetic only'})
        (self.data / 'figure.svg').write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"><rect width="10" height="10"/></svg>',
            encoding='utf-8',
        )

        artifact = lambda name: {'path': name, 'sha256': sha256(self.data / name)}
        evidence = {
            **artifact('measurements.json'),
            'locator': {'type': 'json_pointer', 'pointer': '/rate'},
            'supports': 'The declared synthetic rate only',
        }
        self.posix_leak_user = 'posix_secret_user_42'
        self.win_leak_user = 'win_secret_user_77'
        self.report = {
            'schema_version': 3,
            'analysis_status': 'completed',
            'language': 'en',
            'title': 'Synthetic redacted delivery report',
            'question': 'What rate is recorded?',
            'scope': 'Synthetic contract only',
            'measurement_contract': 'Declared Mbit/s',
            'phenomena': [{
                'id': 'P1',
                'statement': 'The synthetic rate is 12.5 Mbit/s.',
                'status': 'observed',
                'calculation': 'Direct synthetic value',
                'evidence': [evidence],
                'figures': [{**artifact('figure.svg'), 'id': 'fig1', 'caption': 'Synthetic illustration only'}],
                'limitations': 'No physical inference',
                'claim_ids': ['C1'],
            }],
            'findings': [],
            'limitations': 'Synthetic fixture',
            'reproduce': (
                f'"{sys.executable}" -B "{self.skill / "tools" / "write_report.py"}" '
                f'--ledger "{self.data / "ledger.json"}" '
                f'--extra /home/{self.posix_leak_user}/lab/input.csv '
                f'--win C:\\Users\\{self.win_leak_user}\\work\\raw.xlsx'
            ),
            'numeric_claims': {
                'schema_version': 1,
                'artifacts': {'source': artifact('measurements.json')},
                'claims': [{
                    'id': 'C1',
                    'statement': 'Synthetic rate',
                    'operands': {
                        'x': {
                            'artifact': 'source',
                            'locator': {'type': 'json_pointer', 'pointer': '/rate'},
                            'unit': 'Mbit/s',
                            'unit_basis': 'Synthetic rate',
                        },
                    },
                    'expression': 'x',
                    'value': 12.5,
                    'unit': 'Mbit/s',
                    'tolerance': {'absolute': 0, 'relative': 0},
                }],
            },
            'assessment': {
                'execution': {'status': 'completed', 'reason': 'Synthetic calculation'},
                'data_capability': {'status': 'limited', 'reason': 'Synthetic scope'},
                'question_answer': {'status': 'partial', 'reason': 'Descriptive only'},
                'delivery_quality': {
                    'status': 'passed',
                    'reason': 'Historical recorded review only',
                    'checks': [{'id': 'visual', 'status': 'passed', 'reason': 'Historical visual check'}],
                },
            },
            'claim_review': {
                'status': 'passed',
                'reviewer': 'Fixture author',
                'note': 'Mapped fixture',
                'unmapped_statements': [],
            },
            'provenance': {
                'skill_revision': 'fixture',
                'runtime': {
                    'executable': str(Path(sys.executable).resolve()),
                    'python': 'fixture-python',
                    'packages': {},
                },
                'commands': [
                    [
                        str(Path(sys.executable).resolve()),
                        '-B',
                        str(self.skill / 'tools' / 'write_report.py'),
                        f'--ledger={self.data / "ledger.json"}',
                        f'/home/{self.posix_leak_user}/lab/input.csv',
                    ],
                ],
                'artifacts': [
                    {'role': 'source', **artifact('measurements.json')},
                    {'role': 'configuration', **artifact('configuration.json')},
                    *[
                        {
                            'role': 'tool',
                            'path': str(self.skill / 'tools' / name),
                            'sha256': sha256(self.skill / 'tools' / name),
                        }
                        for name in ['write_report.py', 'report_labels.py']
                    ],
                ],
            },
        }
        self.ledger = self.data / 'ledger.json'
        write_json(self.ledger, self.report)
        self.output = self.root / 'redacted_bundle'

    def _assert_no_host_path_leaks(self, text, *, label):
        forbidden = [
            self.host_marker,
            self.posix_leak_user,
            self.win_leak_user,
            str(self.base),
            self.base.as_posix(),
            str(self.root),
            self.root.as_posix(),
            str(self.skill),
            str(self.data),
            str(Path(sys.executable).resolve().parent),
            Path(sys.executable).resolve().parent.as_posix(),
            str(Path.home().resolve()),
            Path.home().resolve().as_posix(),
            str(Path(tempfile.gettempdir()).resolve()),
        ]
        home_user = Path.home().resolve().name
        if len(home_user) >= 4:
            forbidden.append(home_user)
        lowered = text.casefold()
        for token in forbidden:
            if not token:
                continue
            self.assertNotIn(token.casefold(), lowered, f'Leaked host token {token!r} in {label}')
        # No Windows drive paths (e.g. C:\ or E:/) or POSIX home/tmp paths may remain.
        self.assertIsNone(re.search(r'[A-Za-z]:[\\/]', text), f'Leaked drive path in {label}')
        self.assertIsNone(re.search(r'/(?:Users|home|tmp|var|private)/', text), f'Leaked POSIX host path in {label}')

    def test_redacted_snapshot_strips_host_paths_and_reexports_after_move(self):
        presentation = self.data / 'presentation.json'
        theme = self.data / 'theme.json'
        write_json(presentation, {
            'schema_version': 2,
            'language': 'en',
            'summary_ids': ['P1'],
            'item_titles': {'P1': 'Redacted delivery heading'},
            'readings': {'figure:fig1': 'Synthetic figure reading.'},
            'tables': [],
        })
        write_json(theme, {'body_px': 17})

        original_html = self.data / 'original.html'
        export = subprocess.run(
            [
                sys.executable, '-B', '-X', 'utf8',
                str(self.skill / 'tools' / 'write_report.py'),
                '--ledger', str(self.ledger),
                '--output', str(original_html),
                '--format', 'html',
                '--presentation', str(presentation),
                '--theme', str(theme),
            ],
            capture_output=True, text=True, encoding='utf-8',
        )
        self.assertEqual(export.returncode, 0, export.stderr)
        original_audit = self.data / 'original.audit.json'

        manifest = snapshot(
            self.ledger,
            self.output,
            skill_root=self.skill,
            presentation_path=presentation,
            theme_path=theme,
            export_audit_path=original_audit,
            redact_paths=True,
        )

        self.assertEqual(manifest.get('path_redaction', {}).get('enabled'), True)
        self.assertIn('offline re-export', manifest['path_redaction']['scope'])

        ledger_text = (self.output / 'ledger.json').read_text(encoding='utf-8')
        manifest_text = (self.output / 'snapshot_manifest.json').read_text(encoding='utf-8')
        self._assert_no_host_path_leaks(ledger_text, label='archived ledger.json')
        self._assert_no_host_path_leaks(manifest_text, label='snapshot_manifest.json')

        archived = read_json(self.output / 'ledger.json')
        loaded_manifest = read_json(self.output / 'snapshot_manifest.json')

        # Readable basenames and deterministic placeholders are preserved.
        self.assertRegex(loaded_manifest['source_ledger']['path'], r'^<REDACTED_DIR_\d+>/ledger\.json$')
        self.assertRegex(loaded_manifest['skill_root'], r'^<REDACTED_DIR_\d+>$')
        self.assertRegex(loaded_manifest['source_root'], r'^<REDACTED_DIR_\d+>$')
        self.assertEqual(loaded_manifest['skill_root'], loaded_manifest['source_root'])
        self.assertRegex(loaded_manifest['source_reader_edition']['audit_path'], r'^<REDACTED_DIR_\d+>/original\.audit\.json$')
        self.assertRegex(archived['provenance']['runtime']['executable'], r'^<REDACTED_DIR_\d+>/python')
        self.assertIn('write_report.py', archived['reproduce'])
        self.assertIn('input.csv', archived['reproduce'])
        self.assertIn('raw.xlsx', archived['reproduce'])

        # Deterministic directory reuse across ledger & manifest.
        config_dirs = {
            entry['original_path'].split('/')[0]
            for entry in loaded_manifest['explicit_configuration']
        }
        self.assertEqual(len(config_dirs), 1)
        self.assertEqual(
            loaded_manifest['source_ledger']['path'].split('/')[0],
            next(iter(config_dirs)),
        )

        # Move the redacted package to a brand-new folder and invalidate original paths.
        moved = self.base / 'completely_separate_delivery_drop'
        self.output.rename(moved)
        self.data.rename(self.root / 'gone_data')
        self.skill.rename(self.root / 'gone_skill')

        fresh_export = self.base / 'fresh_reexport_out'
        proc = subprocess.run(
            [sys.executable, '-B', '-X', 'utf8', str(moved / 'reexport.py'), '--output-dir', str(fresh_export)],
            cwd=self.base,
            capture_output=True, text=True, encoding='utf-8',
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)

        reexport_status = read_json(fresh_export / 'reexport_result.json')
        self.assertTrue(reexport_status['package_inputs_unchanged'])
        self.assertTrue(reexport_status['source_reader_settings_match'])
        for name in ('report.html', 'report.md', 'report.json'):
            self.assertTrue((fresh_export / name).is_file(), f'Missing {name}')
        self.assertEqual(inspect_html(fresh_export / 'report.html')[0]['errors'], [])
        for name in ('report.html', 'report.md'):
            content = (fresh_export / name).read_text(encoding='utf-8')
            self._assert_no_host_path_leaks(content, label=f're-exported {name}')
        # In report.json, numerical_checks records the recipient's live re-export
        # path, while the embedded ledger and all original sender paths stay clean.
        exported_json = read_json(fresh_export / 'report.json')
        self._assert_no_host_path_leaks(
            json.dumps(exported_json['ledger'], ensure_ascii=False),
            label='re-exported report.json ledger',
        )
        raw_report_json = (fresh_export / 'report.json').read_text(encoding='utf-8').casefold()
        for sender_token in (
            self.host_marker,
            self.posix_leak_user,
            self.win_leak_user,
            str(self.root),
            str(self.skill),
            str(self.data),
            str(self.output),
            str(Path(sys.executable).resolve().parent),
        ):
            self.assertNotIn(sender_token.casefold(), raw_report_json)

    def test_cli_redact_paths_flag_redacts_argv_and_cwd(self):
        cli_out = self.root / 'cli_redacted_bundle'
        proc = subprocess.run(
            [
                sys.executable, '-B', '-X', 'utf8',
                str(SKILL / 'tools' / 'snapshot_report.py'),
                '--ledger', str(self.ledger),
                '--output-dir', str(cli_out),
                '--skill-root', str(self.skill),
                '--redact-paths',
            ],
            cwd=self.root,
            capture_output=True, text=True, encoding='utf-8',
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)

        ledger_text = (cli_out / 'ledger.json').read_text(encoding='utf-8')
        manifest_text = (cli_out / 'snapshot_manifest.json').read_text(encoding='utf-8')
        self._assert_no_host_path_leaks(ledger_text, label='CLI archived ledger.json')
        self._assert_no_host_path_leaks(manifest_text, label='CLI snapshot_manifest.json')

        manifest = read_json(cli_out / 'snapshot_manifest.json')
        self.assertTrue(manifest['path_redaction']['enabled'])
        self.assertEqual(manifest['snapshot_operation']['invocation'], 'cli')
        self.assertRegex(manifest['snapshot_operation']['cwd'], r'^<REDACTED_DIR_\d+>$')
        self.assertIn('--redact-paths', manifest['snapshot_operation']['argv'])

        # Move and re-export.
        moved = self.base / 'cli_moved_drop'
        cli_out.rename(moved)
        fresh = self.base / 'cli_fresh_export'
        reexp = subprocess.run(
            [sys.executable, '-B', '-X', 'utf8', str(moved / 'reexport.py'), '--output-dir', str(fresh)],
            cwd=self.base,
            capture_output=True, text=True, encoding='utf-8',
        )
        self.assertEqual(reexp.returncode, 0, reexp.stderr or reexp.stdout)
        self.assertTrue(read_json(fresh / 'reexport_result.json')['package_inputs_unchanged'])

    def test_default_redact_paths_false_preserves_unredacted_manifest(self):
        manifest = snapshot(self.ledger, self.output, skill_root=self.skill)
        self.assertNotIn('path_redaction', manifest)
        self.assertEqual(manifest['source_ledger']['path'], str(self.ledger.resolve()))
        self.assertEqual(manifest['skill_root'], str(self.skill.resolve()))


if __name__ == '__main__':
    unittest.main()
