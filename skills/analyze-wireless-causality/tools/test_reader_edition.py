"""Reader release contracts on synthetic evidence; no business inputs."""
import json
import copy
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from common import sha256, write_json
from snapshot_report import snapshot
from test_report_design import fixture, presentation
from write_report import render


class ReaderEditionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.report = fixture(self.root)
        image = self.root / 'phase.svg'
        image.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="80"><text x="4" y="30">Synthetic 12.125</text></svg>', encoding='utf-8')
        self.report['phenomena'][0]['figures'] = [
            {'id': 'phase', 'path': image.name, 'sha256': sha256(image), 'caption': 'Synthetic phase distribution.'}]
        self.presentation = presentation()
        self.presentation.update(schema_version=2, readings={
            'figure:phase': 'The first synthetic phase has the lower observed value.',
            'table:T1': 'Rows A and B differ in observed delivery; the last row is a small value.'})
        self.ledger = self.root / 'ledger.json'
        self.config = self.root / 'presentation.json'
        write_json(self.ledger, self.report)
        write_json(self.config, self.presentation)
        self.reader = self.root / 'reader.html'
        render(self.report, self.root, self.reader, self.ledger, self.presentation, 'html')
        self.audit = self.root / 'reader.audit.json'

    def descriptor(self, path):
        return {'path': str(path), 'sha256': sha256(path)}

    def request(self):
        return {'schema_version': 1, 'ledger': self.descriptor(self.ledger),
                'presentation': self.descriptor(self.config), 'reader': self.descriptor(self.reader),
                'audit': self.descriptor(self.audit), 'renderer': {'kind': 'standard'}}

    def check(self, request=None):
        from check_reader_edition import check
        return check(self.request() if request is None else request, self.root)

    def rewrite_reader(self, text):
        self.reader.write_text(text, encoding='utf-8')

    def test_standard_edition_covers_content_without_certifying_interpretation(self):
        result = self.check()
        self.assertEqual(result['status'], 'passed')
        self.assertEqual(result['coverage']['items']['expected'], ['P1'])
        self.assertEqual(result['coverage']['claims']['expected'], ['C1', 'C2', 'C3'])
        self.assertEqual(result['coverage']['figures']['expected'], ['phase'])
        self.assertEqual(result['coverage']['tables']['expected'], ['T1'])
        self.assertFalse(result['semantic_truth_verified_by_software'])
        self.assertEqual(result['visual_review'], 'not_checked')
        self.assertEqual(result['portability']['status'], 'not_checked')

    def test_missing_figure_or_reading_or_claim_is_detected(self):
        original = self.reader.read_text(encoding='utf-8')
        changes = [('data-reader-figure="phase"', 'data-unregistered-figure="phase"', 'figures'),
                   ('data-reader-reading="figure:phase"', 'data-unregistered-reading="figure:phase"', 'readings'),
                   ('data-reader-table="T1"', 'data-unregistered-table="T1"', 'tables'),
                   ('data-reader-item="P1"', 'data-unregistered-item="P1"', 'items'),
                   ('data-reader-claim="C2"', 'data-unregistered-claim="C2"', 'claims')]
        for before, after, category in changes:
            with self.subTest(category=category):
                self.assertIn(before, original)
                self.rewrite_reader(original.replace(before, after))
                result = self.check()
                self.assertEqual(result['status'], 'failed')
                self.assertEqual(result['coverage'][category]['status'], 'failed')
        self.rewrite_reader(original)

    def test_hidden_marker_does_not_establish_visible_coverage(self):
        original = self.reader.read_text(encoding='utf-8')
        self.rewrite_reader(original.replace('data-reader-figure="phase"', 'hidden data-reader-figure="phase"'))
        self.assertEqual(self.check()['coverage']['figures']['status'], 'failed')

    def test_changed_embedded_figure_is_not_accepted_with_unchanged_id(self):
        import base64
        original = self.reader.read_text(encoding='utf-8')
        before = base64.b64encode((self.root / 'phase.svg').read_bytes()).decode('ascii')
        after = base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg"><text>Other data</text></svg>').decode('ascii')
        self.rewrite_reader(original.replace(before, after))
        result = self.check()
        self.assertEqual(result['status'], 'failed')
        self.assertTrue(any(c['id'] == 'figure_bytes' and c['status'] == 'failed' for c in result['checks']))

    def test_numeric_table_value_columns_and_claim_binding_are_checked(self):
        original = self.reader.read_text(encoding='utf-8')
        table = re.search(r'<table data-reader-table="T1">.*?</table>', original, re.S).group()
        mutations = [table.replace('>12.12', '>121.3', 1),
                     table.replace('<td>A</td>', '', 1),
                     table.replace('href="#claim-4331"', 'href="#claim-4332"', 1)]
        for mutated in mutations:
            with self.subTest(table=mutated[:120]):
                self.assertNotEqual(mutated, table)
                self.rewrite_reader(original.replace(table, mutated))
                result = self.check()
                self.assertEqual(result['status'], 'failed')
                self.assertTrue(any(c['id'] == 'table_values' and c['status'] == 'failed' for c in result['checks']))
        self.rewrite_reader(original)

    def test_numeric_cell_rejects_extra_exposed_number_outside_value_marker(self):
        original = self.reader.read_text(encoding='utf-8')
        value = '<span data-reader-cell="C1">12.12</span>'
        self.assertIn(value, original)
        self.rewrite_reader(original.replace(value, value+' 9999.0', 1))
        result = self.check()
        self.assertEqual(result['status'], 'failed')
        self.assertTrue(any(c['id'] == 'table_values' and c['status'] == 'failed' for c in result['checks']))

    def test_numeric_claim_link_requires_existing_target_in_matching_claim_record(self):
        original = self.reader.read_text(encoding='utf-8')
        self.assertIn('id="claim-4331"', original)
        self.rewrite_reader(original.replace('id="claim-4331"', 'id="missing-claim-target"', 1))
        result = self.check()
        self.assertEqual(result['status'], 'failed')
        self.assertTrue(any(c['id'] == 'table_values' and c['status'] == 'failed' for c in result['checks']))

    def test_exposed_img_marker_with_alt_is_supported(self):
        original = self.reader.read_text(encoding='utf-8')
        figure = re.search(r'<figure data-reader-figure="phase">.*?</figure>', original, re.S).group()
        image = re.search(r'<img [^>]+>', figure).group()
        image = image.replace('<img ', '<img data-reader-figure="phase" ', 1)
        self.rewrite_reader(original.replace(figure, image))
        self.assertEqual(self.check()['status'], 'passed')
        self.rewrite_reader(original.replace(figure, re.sub(r'alt="[^"]*"', 'alt=""', image)))
        self.assertEqual(self.check()['coverage']['figures']['status'], 'failed')

    def test_audit_content_binding_is_checked_not_only_audit_hash(self):
        audit = json.loads(self.audit.read_text(encoding='utf-8'))
        audit['ledger']['question'] = 'A different question'
        write_json(self.audit, audit)
        # Fresh hashes are not permission to attach another semantic edition.
        result = self.check()
        self.assertEqual(result['status'], 'failed')
        self.assertTrue(any(c['id'] == 'audit_binding' and c['status'] == 'failed' for c in result['checks']))

    def test_audit_base_is_bound_even_with_a_matching_hash(self):
        original = self.reader.read_text(encoding='utf-8')
        digest = sha256(self.audit)
        audit = json.loads(self.audit.read_text(encoding='utf-8'))
        for base in (str(self.root / 'other'), '.', None):
            with self.subTest(base=base):
                audit['ledger_base'] = base
                write_json(self.audit, audit)
                self.rewrite_reader(original.replace(digest, sha256(self.audit)))
                result = self.check()
                self.assertEqual(result['status'], 'failed')
                self.assertEqual(
                    {row['id'] for row in result['checks'] if row['status'] == 'failed'},
                    {'audit_binding'})

    def test_unlinked_audit_is_detected(self):
        original = self.reader.read_text(encoding='utf-8')
        self.rewrite_reader(original.replace('href="reader.audit.json"', 'href="#appendix"'))
        result = self.check()
        self.assertEqual(result['status'], 'failed')
        self.assertTrue(any(c['id'] == 'audit_link' and c['status'] == 'failed' for c in result['checks']))

    def custom_request(self):
        request = self.request()
        entry = self.root / 'custom_renderer.py'
        entry.write_text("raise RuntimeError('must never execute during checking')\n", encoding='utf-8')
        request['renderer'] = {'kind': 'custom', 'entrypoint': self.descriptor(entry),
                               'dependencies': [], 'configurations': [self.descriptor(self.config)]}
        return request

    def test_custom_without_portable_companion_is_partial_and_never_executes_code(self):
        result = self.check(self.custom_request())
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['portability']['status'], 'not_checked')
        self.assertEqual(result['portability']['custom_layout_reexport'], 'unsupported')
        self.assertFalse(result['renderer_code_executed'])

    def test_custom_configuration_is_verified_once_and_rechecked_at_completion(self):
        config = self.root / 'custom-settings.json'
        write_json(config, {'version': 1})
        request = self.custom_request()
        request['renderer']['configurations'].append(self.descriptor(config))
        checks = []

        def change_after_hash(path):
            digest = sha256(path)
            if path == config:
                checks.append(digest)
                if len(checks) == 1:
                    write_json(config, {'version': 2})
            return digest

        with patch('check_reader_edition.sha256', side_effect=change_after_hash):
            result = self.check(request)
        self.assertEqual(len(checks), 2)
        self.assertEqual(result['status'], 'failed')
        self.assertEqual({row['id'] for row in result['checks'] if row['status'] == 'failed'}, {'inputs_unchanged'})

    def test_companion_snapshot_checks_real_package_and_source_edition(self):
        package = self.root / 'frozen'
        snapshot(self.ledger, package, presentation_path=self.config, export_audit_path=self.audit)
        request = self.custom_request()
        request['standard_companion'] = {'reader': self.descriptor(self.reader), 'audit': self.descriptor(self.audit),
                                         'snapshot_manifest': self.descriptor(package / 'snapshot_manifest.json')}
        result = self.check(request)
        self.assertEqual(result['status'], 'passed')
        self.assertEqual(result['portability']['status'], 'package_verified_not_executed')
        self.assertEqual(result['portability']['custom_layout_reexport'], 'unsupported')
        (package / 'reexport.py').write_text('changed', encoding='utf-8')
        result = self.check(request)
        self.assertEqual(result['status'], 'failed')

    def test_repeated_reading_is_advisory_and_shared_method_is_allowed(self):
        self.presentation['readings']['table:T1'] = self.presentation['readings']['figure:phase']
        write_json(self.config, self.presentation)
        self.reader = self.root / 'shared-method.html'
        render(self.report, self.root, self.reader, self.ledger, self.presentation, 'html')
        self.audit = self.root / 'shared-method.audit.json'
        result = self.check()
        self.assertEqual(result['status'], 'passed')
        self.assertTrue(any(c['code'] == 'repeated_visual_reading' for c in result['review_cues']))

    def test_split_tables_allow_reused_claims_and_different_display_precision(self):
        from report_design import load_theme
        wide = copy.deepcopy(self.presentation['tables'][0])
        wide.update(id='wide', title='Split display precision')
        width = load_theme()['table_columns']+2
        wide['columns'] = [{'label': 'Run'}]+[{'label': 'Value '+str(i), 'unit': 'Mbit/s'} for i in range(width)]
        wide['rows'] = [['A']+[{'claim_id': 'C1', 'significant_digits': 3 if i % 2 else 6} for i in range(width)]]
        self.presentation['tables'].append(wide)
        self.presentation['readings']['table:wide'] = 'The same source value is displayed at declared precisions.'
        write_json(self.config, self.presentation)
        self.reader = self.root / 'split.html'
        render(self.report, self.root, self.reader, self.ledger, self.presentation, 'html')
        self.audit = self.root / 'split.audit.json'
        self.assertEqual(self.check()['status'], 'passed')

    def test_cli_distinguishes_partial_custom_contract(self):
        request = self.root / 'custom-request.json'
        output = self.root / 'partial.json'
        write_json(request, self.custom_request())
        completed = subprocess.run([sys.executable, '-B', str(Path(__file__).with_name('check_reader_edition.py')),
                                    '--request', str(request), '--output', str(output)], capture_output=True)
        self.assertEqual(completed.returncode, 2, completed.stderr.decode(errors='replace'))
        result = json.loads(output.read_text(encoding='utf-8'))
        self.assertEqual(result['status'], 'partial')
        self.assertFalse(result['renderer_code_executed'])

    def test_fresh_snapshot_hashes_do_not_allow_changed_ledger_meaning(self):
        package = self.root / 'frozen'
        snapshot(self.ledger, package, presentation_path=self.config, export_audit_path=self.audit)
        manifest_path = package / 'snapshot_manifest.json'
        archived_path = package / 'ledger.json'
        archived = json.loads(archived_path.read_text(encoding='utf-8'))
        archived['question'] = 'A different archived scientific question'
        write_json(archived_path, archived)
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        manifest['archived_ledger']['sha256'] = sha256(archived_path)
        write_json(manifest_path, manifest)
        request = self.request()
        request['snapshot_manifest'] = self.descriptor(manifest_path)
        result = self.check(request)
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['portability']['status'], 'failed')

    def test_cli_protects_input_and_evidence_outputs(self):
        request = self.root / 'request.json'
        write_json(request, self.request())
        tool = str(Path(__file__).with_name('check_reader_edition.py'))
        valid_output = self.root / 'checked.json'
        completed = subprocess.run([sys.executable, '-B', tool, '--request', str(request),
                                    '--output', str(valid_output)], capture_output=True)
        self.assertEqual(completed.returncode, 0, completed.stderr.decode(errors='replace'))
        self.assertEqual(json.loads(valid_output.read_text(encoding='utf-8'))['status'], 'passed')
        evidence = self.root / 'measurements.json'
        before = evidence.read_bytes()
        completed = subprocess.run([sys.executable, '-B', tool,
                                    '--request', str(request), '--output', str(evidence)], capture_output=True)
        self.assertNotEqual(completed.returncode, 0)
        self.assertEqual(evidence.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
