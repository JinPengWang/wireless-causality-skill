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

    def test_sidecar_compacts_visible_evidence_and_preserves_exact_sources(self):
        self.config['claim_index'] = 'sidecar'
        self.config['sections'][0]['claim_ids'] = ['C2']
        html = self.export()
        markdown = self.export('markdown')
        for reader in (html, markdown):
            self.assertIn('Evidence delivery', reader)
            self.assertIn('Audit companion', reader)
            self.assertIn('reader.audit.json', reader)
            self.assertNotIn(anchor('claim', 'C1'), reader)
            self.assertNotIn(anchor('claim', 'C2'), reader)
            self.assertNotIn('/values', reader)
        self.assertIn('data-reader-cell="C1">12.12</span>', html)
        self.assertIn('data-reader-section-field="evidence_id">Evidence delivery</p>', html)
        self.assertIn('<a class="screen-companion-link" href="reader.audit.json">reader.audit.json</a>', html)
        self.assertIn('<span class="print-companion-label">reader.audit.json</span>', html)
        self.assertNotIn('<h2 id="appendix">', html)
        self.assertNotIn('data-reader-evidence=', html)
        audit = json.loads(self.audit.read_text(encoding='utf-8'))
        self.assertEqual(audit['ledger'], self.report)
        self.assertEqual(len(audit['numerical_checks']['claims']), 3)
        self.assertEqual(audit['reader_index'], {'sections': {'delivery': {
            'claims': {
                'C2': {'check': '/numerical_checks/claims/1', 'claim': '/ledger/numeric_claims/claims/1'},
                'C1': {'check': '/numerical_checks/claims/0', 'claim': '/ledger/numeric_claims/claims/0'},
            },
            'evidence': {'P1/1': '/ledger/phenomena/0/evidence/0'},
            'figures': {'phase': '/ledger/phenomena/0/figures/0'},
            'tables': {'T1': '/presentation/presentation/tables/0'},
        }}})
        self.assertEqual(self.check()['status'], 'passed')

    def test_sidecar_rejects_tampered_cell_marker_or_value_and_evidence_id(self):
        self.config['claim_index'] = 'sidecar'
        html = self.export()
        for original, changed, failed_check in [
            ('data-reader-cell="C1">12.12', 'data-reader-cell="C1">99.99', 'table_values'),
            ('data-reader-cell="C1">12.12', 'data-reader-cell="C2">12.12', 'table_values'),
            ('Mbit/s)', 'kbit/s)', 'table_values'),
            ('>Evidence delivery</p>', '>Evidence changed</p>', 'result_sections'),
            ('>Evidence delivery</p>', '>Evidence <a href="reader.audit.json">delivery</a></p>', 'result_sections'),
            ('</main>', '<a href="#'+anchor('claim', 'C1')+'">C1</a></main>', 'sidecar_claim_links'),
        ]:
            with self.subTest(changed=changed):
                self.assertIn(original, html)
                self.html.write_text(html.replace(original, changed), encoding='utf-8')
                result = self.check()
                self.assertEqual(result['status'], 'failed')
                self.assertIn(failed_check, {row['id'] for row in result['checks'] if row['status'] == 'failed'})

    def test_sidecar_rejects_tampered_index_even_with_a_matching_hash(self):
        self.config['claim_index'] = 'sidecar'
        html = self.export()
        digest = sha256(self.audit)
        audit = json.loads(self.audit.read_text(encoding='utf-8'))
        audit['reader_index']['sections']['delivery']['evidence']['P1/1'] = '/ledger/phenomena/1/evidence/0'
        write_json(self.audit, audit)
        self.html.write_text(html.replace(digest, sha256(self.audit)), encoding='utf-8')
        result = self.check()
        self.assertEqual(result['status'], 'failed')
        self.assertEqual({row['id'] for row in result['checks'] if row['status'] == 'failed'}, {'reader_index_binding'})

    def test_result_reader_checks_main_heading_question_and_table_context(self):
        self.config['claim_index'] = 'sidecar'
        table = self.config['tables'][0]
        html = self.export()
        for original, changed in [
            (self.report['title'], 'The intervention was proven'),
            (self.report['question'], 'How large was the causal effect?'),
            (table['title'] + '</caption>', 'Identified intervention effect</caption>'),
            (table['note'], 'The denominator includes unmatched samples.'),
        ]:
            with self.subTest(changed=changed):
                self.assertIn(original, html)
                self.html.write_text(html.replace(original, changed), encoding='utf-8')
                self.assertEqual(self.check()['status'], 'failed')

    def test_result_reader_accepts_legacy_standard_header_and_table_note_markup(self):
        self.config['tables'][0]['note'] = 'First denominator note.\n\nSecond note.'
        html = self.export()
        self.assertEqual(self.check()['status'], 'passed')
        legacy = html.replace(' data-reader-section-field="question"', '').replace(' data-reader-table-note="T1-1"', '')
        self.assertNotEqual(legacy, html)
        self.html.write_text(legacy, encoding='utf-8')
        self.assertEqual(self.check()['status'], 'passed')
        self.html.write_text(legacy.replace('Second note.', 'Wrong denominator.'), encoding='utf-8')
        self.assertEqual(self.check()['status'], 'failed')

    def test_custom_result_reader_binds_explicit_context_markers(self):
        html = self.export().replace('class="lead" data-reader-section-field="question"',
                                     'data-reader-section-field="question"').replace('small-table', 'custom-exhibit')
        entrypoint = self.root/'custom.py'
        entrypoint.write_text('# Synthetic custom renderer descriptor\n', encoding='utf-8')

        def check_custom(contents):
            self.html.write_text(contents, encoding='utf-8')
            renderer = {'kind': 'custom', 'entrypoint': descriptor(entrypoint), 'dependencies': [],
                        'configurations': [descriptor(self.presentation_path)]}
            request = {'schema_version': 1, 'renderer': renderer, 'ledger': descriptor(self.ledger),
                       'presentation': descriptor(self.presentation_path), 'reader': descriptor(self.html),
                       'audit': descriptor(self.audit)}
            return check(request, self.root)

        self.assertEqual(check_custom(html)['status'], 'partial')
        self.assertEqual(check_custom(html.replace(self.config['tables'][0]['note'], 'Wrong denominator.'))['status'],
                         'failed')

    def test_sidecar_print_name_matches_the_checked_file(self):
        self.config['claim_index'] = 'sidecar'
        html = self.export()
        marker = '<span class="print-companion-label">reader.audit.json</span>'
        self.assertIn(marker, html)
        for replacement in ('', marker+marker, marker.replace('reader.audit.json', 'other.audit.json'),
                            '<a href="reader.audit.json">'+marker+'</a>'):
            with self.subTest(replacement=replacement):
                self.html.write_text(html.replace(marker, replacement), encoding='utf-8')
                result = self.check()
                self.assertEqual(result['status'], 'failed')
                self.assertEqual(
                    {row['id'] for row in result['checks'] if row['status'] == 'failed'},
                    {'print_companion'})

    def test_sidecar_evidence_ids_are_localized_and_stay_stable(self):
        self.report['language'] = 'zh'
        self.config['claim_index'] = 'sidecar'
        html = self.export()
        self.assertIn('data-reader-section-field="evidence_id">证据 delivery</p>', html)
        self.assertIn('复核材料', html)
        audit = json.loads(self.audit.read_text(encoding='utf-8'))
        self.assertEqual(list(audit['reader_index']['sections']), ['delivery'])
        self.assertEqual(self.check()['status'], 'passed')

    def test_sidecar_accepts_compact_and_legacy_custom_labels(self):
        from report_labels import EN, RESULT_EN
        compact = {
            'analysis_status': 'État', 'continued': 'suite', 'evidence_id': 'Preuve',
            'evidence_index': 'Pièce justificative', 'figure': 'Figure',
            'limitations': 'Limites', 'next_test': 'Prochain essai', 'no_items': 'Aucun résultat',
            'results': 'Résultats', 'scope': 'Périmètre', 'status_blocked': 'Bloqué',
            'status_partial': 'Partiel', 'summary': 'Résumé', 'table': 'Tableau', 'title': 'Diagnostic',
        }
        self.report['language'] = 'fr'
        self.config.update(language='fr', claim_index='sidecar')
        for profile, custom in [('compact', compact), ('legacy', {**EN, **RESULT_EN, **compact})]:
            with self.subTest(profile=profile):
                self.config['labels'] = custom
                self.html = self.root / (profile + '.html')
                self.audit = self.root / (profile + '.audit.json')
                html = self.export()
                self.assertIn('Preuve delivery', html)
                self.assertIn('Pièce justificative', html)
                self.assertEqual(self.check()['status'], 'passed')
        self.config['labels'] = {key: value for key, value in compact.items() if key != 'evidence_id'}
        with self.assertRaisesRegex(ValueError, 'evidence_id'):
            self.export()

    def test_explicit_full_preserves_cards_and_links(self):
        self.config['claim_index'] = 'full'
        html = self.export()
        self.assertIn('href="#'+anchor('claim', 'C1')+'"', html)
        self.assertIn('data-reader-claim="C1"', html)
        self.assertIn('data-reader-evidence="P1/1"', html)
        self.assertNotIn('reader_index', json.loads(self.audit.read_text(encoding='utf-8')))
        self.assertEqual(self.check()['status'], 'passed')

    def test_invalid_claim_index_profiles_fail_before_export(self):
        for value in ('none', None, []):
            with self.subTest(value=value):
                self.config['claim_index'] = value
                with self.assertRaisesRegex(ValueError, 'claim_index'):
                    self.export()
                self.assertFalse(self.html.exists())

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
