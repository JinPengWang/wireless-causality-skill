"""Result-oriented reader contracts exercised on reusable synthetic evidence."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from check_reader_edition import check
from common import sha256, write_json
from report_writer import anchor
from reexport_report import reexport
from snapshot_report import snapshot
from test_report_design import fixture, presentation
from write_report import render


def descriptor(path):
    return {'path': str(path), 'sha256': sha256(path)}


class ResultPresentationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.report = fixture(self.root)
        other = copy.deepcopy(self.report['phenomena'][0])
        other.update(id='P2', statement='Reference observation stays in the full ledger.', claim_ids=['C3'])
        self.report['phenomena'].append(other)
        image = self.root / 'phase.svg'
        image.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="50"/>', encoding='utf-8')
        self.report['phenomena'][0]['figures'] = [
            {'id': 'phase', 'path': image.name, 'sha256': sha256(image), 'caption': 'Observed delivery by phase.'}]
        table = presentation()['tables'][0]
        table['rows'] = table['rows'][:1]
        self.config = {
            'schema_version': 3,
            'summary': 'The observed contrast varies across the supplied recordings.',
            'sections': [{
                'id': 'delivery', 'title': 'Where did delivery differ?', 'item_ids': ['P1'],
                'result': 'Only the first comparison supports the observed delivery difference.',
                'limitations': 'The second condition provides a counterexample.',
                'next_step': 'Repeat the paired comparison at the receiver.',
                'figure_ids': ['phase'], 'table_ids': ['T1'],
                'evidence': [{'item_id': 'P1', 'evidence_index': 0}],
            }],
            'tables': [table],
            'readings': {'figure:phase': 'The chart shows the observation for the first phase.',
                         'table:T1': 'This row records one receiver measurement.'},
        }
        self.ledger = self.root / 'ledger.json'
        self.presentation_path = self.root / 'presentation.json'
        self.html = self.root / 'reader.html'
        self.audit = self.root / 'reader.audit.json'

    def export(self, output_format='html'):
        write_json(self.ledger, self.report)
        write_json(self.presentation_path, self.config)
        output = self.html if output_format == 'html' else self.root / 'reader.md'
        render(self.report, self.root, output, self.ledger, self.config, output_format)
        return output.read_text(encoding='utf-8')

    def check(self, reader=None, audit=None, ledger=None, config=None):
        first = self.html if reader is None else reader
        return check({'schema_version': 1, 'ledger': descriptor(ledger or self.ledger),
                      'presentation': descriptor(config or self.presentation_path), 'reader': descriptor(first),
                      'audit': descriptor(audit or self.audit), 'renderer': {'kind': 'standard'}}, self.root)

    def test_reading_edition_groups_results_without_printing_the_ledger(self):
        html = self.export()
        markdown = self.export('markdown')
        for reader in [html, markdown]:
            self.assertIn('Where did delivery differ?', reader)
            self.assertIn('The second condition provides a counterexample.', reader)
            self.assertIn('Repeat the paired comparison at the receiver.', reader)
            self.assertIn('The chart shows the observation for the first phase.', reader)
            self.assertIn('/values', reader)
            self.assertNotIn('Reference observation stays in the full ledger.', reader)
            self.assertNotIn('Direct values in the declared recording population.', reader)
            self.assertNotIn(anchor('claim', 'C3'), reader)
        self.assertIn('href="#'+anchor('claim', 'C1')+'"', html)
        audit = json.loads(self.audit.read_text(encoding='utf-8'))
        self.assertEqual(audit['ledger'], self.report)
        self.assertEqual(len(audit['numerical_checks']['claims']), 3)
        self.assertEqual(self.check()['status'], 'passed')

    def test_reader_detects_changed_result_and_evidence_target(self):
        original = self.export()
        for original_text, replacement in [
            ('Only the first comparison supports', 'Both comparisons establish'),
            ('The second condition provides a counterexample.', 'Both conditions agree.'),
            ('Causal effects are not identified.', 'The causal effect is confirmed.'),
            ('data-reader-section="delivery"', 'data-reader-section="extra"'),
            ('href="measurements.json"', 'href="configuration.json"'),
            ('Observed delivery by phase.</figcaption>', 'Verified causal effect.</figcaption>'),
            ('>12.125 Mbit/s · Passed<', '>32.125 Mbit/s · Passed<'),
        ]:
            with self.subTest(original=original_text):
                self.assertIn(original_text, original)
                self.html.write_text(original.replace(original_text, replacement), encoding='utf-8')
                self.assertEqual(self.check()['status'], 'failed')

    def test_reader_rejects_a_reading_moved_outside_its_result_section(self):
        html = self.export()
        reading = '<p class="visual-reading" data-reader-reading="figure:phase">The chart shows the observation for the first phase.</p>'
        self.assertIn(reading, html)
        separated = html.replace(reading, '').replace('</main>', reading+'</main>')
        self.html.write_text(separated, encoding='utf-8')
        self.assertEqual(self.check()['status'], 'failed')

    def test_blocked_edition_discloses_unavailable_result_without_a_figure(self):
        self.report.update(analysis_status='blocked', phenomena=[], limitations='The receiver log is missing.')
        self.report['numeric_claims'] = {'schema_version': 1, 'claims': [], 'artifacts': {}}
        self.report['assessment'].update(
            execution={'status': 'blocked', 'reason': 'Receiver data unavailable'},
            question_answer={'status': 'unanswered', 'reason': 'Delivery cannot be calculated'})
        self.config = {'schema_version': 3, 'sections': [], 'summary': 'No receiver delivery result is available.'}
        html = self.export()
        self.assertIn('The receiver log is missing.', html)
        self.assertIn('No receiver delivery result is available.', html)
        self.assertNotIn('<figure', html)
        self.assertEqual(self.check()['status'], 'passed')

    def test_rejects_references_outside_the_selected_items(self):
        self.config['sections'][0]['evidence'][0]['item_id'] = 'P2'
        with self.assertRaisesRegex(ValueError, 'evidence'):
            self.export()
        self.assertFalse(self.html.exists())

    def test_moved_snapshot_reexports_result_edition_with_local_evidence(self):
        self.export()
        package = self.root / 'frozen'
        snapshot(self.ledger, package, presentation_path=self.presentation_path, export_audit_path=self.audit)
        moved = self.root / 'moved'
        package.rename(moved)
        (self.root / 'measurements.json').unlink()
        destination = self.root / 'reexported'
        reexport(moved, destination, formats=('html',))
        manifest = json.loads((moved / 'snapshot_manifest.json').read_text(encoding='utf-8'))
        config = next(row['snapshot_path'] for row in manifest['explicit_configuration'] if row['usage'] == 'presentation')
        result = self.check(destination / 'report.html', destination / 'report.audit.json',
                            moved / 'ledger.json', moved / config)
        self.assertEqual(result['status'], 'passed')


if __name__ == '__main__':
    unittest.main()
