"""Synthetic inventory observations for explicit field-profile handoff tests."""
import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import openpyxl
from build_windows import build
from common import sha256, source_paths, table_rows
from field_semantics import inspect_fields
from quality_profile import profile


class SemanticHandoffTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.reference = self.root / 'spec.json'
        self.reference.write_text('{"revision": 1}', encoding='utf-8')
        self.profile_path = self.root / 'definitions' / 'inventory.json'
        self.profile_path.parent.mkdir()

    def table(self, columns, rows, suffix='.csv'):
        path = self.root / ('inventory' + suffix)
        if suffix == '.xlsx':
            book = openpyxl.Workbook()
            book.active.append(columns)
            for row in rows:
                book.active.append(row)
            book.save(path)
            book.close()
        else:
            with path.open('w', newline='', encoding='utf-8') as stream:
                writer = csv.writer(stream, delimiter='\t' if suffix == '.tsv' else ',')
                writer.writerow(columns)
                writer.writerows(rows)
        self.source = {'path': str(path)}

    def declare(self, codes, aliases=None):
        fields = [{'id': name, 'columns': [name] + (aliases or {}).get(name, []),
                   'meaning': 'Synthetic inventory field', 'kind': None, 'unit': None,
                   'direction': None, 'time_support': None, 'limitations': [],
                   'references': [{'id': 'spec', 'locator': 'revision'}], 'missing_values': values}
                  for name, values in codes.items()]
        definition = {'schema_version': 1, 'id': 'inventory', 'applicability': 'Synthetic inventory only',
                      'references': [{'id': 'spec', 'path': '../spec.json', 'sha256': sha256(self.reference)}],
                      'fields': fields}
        self.profile_path.write_text(json.dumps(definition), encoding='utf-8')
        self.source['field_profile'] = {'path': str(self.profile_path), 'sha256': sha256(self.profile_path)}

    def quality(self, **options):
        return {'schema_version': 1, 'source': self.source, 'density_window_s': 1, 'gap_threshold_s': 2,
                'time': {'column': 'at', 'origin': 0, 'scale': 1}, **options}

    def windows(self, kind='event_count', **options):
        time = {'start': 'at', 'origin': 0, 'scale': 1, 'split_policy': 'reject'}
        if kind.startswith('event'):
            time['observation_interval'] = [0, 1]
        else:
            time['end'] = 'until'
        metric = {'kind': kind, 'name': 'stock', 'unit': 'u', 'definition': 'Inventory', 'scale': 1, **options}
        metadata = {'run_id': 'batch', 'entity': 'bin', 'direction': 'in', 'condition': 'count', 'pair_id': 'one'}
        return {'schema_version': 1, 'window_s': 1, 'sources': [
            {**self.source, 'capture_complete': True, 'time': time, 'metrics': [metric], 'metadata': metadata}]}

    def both_raise(self, message):
        for call, arg in [(profile, self.quality()), (build, self.windows())]:
            with self.subTest(tool=call.__name__), self.assertRaisesRegex(ValueError, message):
                call(arg)

    def test_exact_alias_and_coverage_match_inspection_and_selected_rows(self):
        self.table(['at', 'until', 'pieces', 'bin'], [
            [0, 1, 0, 'east'], [1, 2, -5, 'east'], [2, 3, '', 'east'], [3, 4, 4, 'west'], [4, 5, 3, '?']])
        self.declare({'count': ['-5'], 'bin': ['?'], 'optional': []}, {'count': ['pieces']})
        inspected = inspect_fields({'schema_version': 1, 'source': {'path': self.source['path']},
                                    'profile': self.source['field_profile']})
        self.source['where'] = {'bin': ['east']}
        q = profile(self.quality())
        result = build(self.windows('interval_mean', column='pieces', value_map={'0': 0, '-5': 5, 'None': 2, '': 1}))
        src = result['sources'][0]
        self.assertEqual(q['source']['field_profile'], src['field_profile'])
        info = src['field_profile']
        self.assertEqual(info['sha256'], sha256(self.profile_path))
        self.assertEqual(info['absent_field_ids'], ['optional'])
        self.assertEqual(info['unmapped_columns'], ['at', 'until'])
        self.assertEqual(info['bindings']['pieces']['field_id'], 'count')
        self.assertEqual(info['bindings']['pieces']['scanned'], inspected['fields'][0]['coverage'])
        self.assertEqual(info['bindings']['pieces']['selected'], {'observed': 1, 'blank': 1, 'declared_missing': 1})
        self.assertEqual(info['bindings']['bin']['scanned']['declared_missing'], 1)
        for counts in [q, src]:
            self.assertEqual((counts['scanned_rows'], counts['selected_rows']), (5, 3))
        self.assertEqual((src['valid_metric_rows'], src['invalid_metric_rows']), ({'stock': 1}, {'stock': 2}))
        self.assertEqual([(w['value'], w['coverage']) for w in result['windows']], [(0, 1), (None, 0), (None, 0)])
        self.assertEqual(set(source_paths(result)), {self.source['path'], str(self.profile_path), str(self.reference)})

    def test_ratio_discards_both_components_when_either_is_missing(self):
        self.table(['at', 'until', 'sold', 'stock'], [
            [0, .25, 0, 3], [.25, .5, -1, 3], [.5, .75, 5, 99], [.75, 1, 2, 5]], '.tsv')
        self.declare({'sold': ['-1'], 'stock': ['99']})
        row = build(self.windows('ratio', numerator='sold', denominator='stock'))['windows'][0]
        self.assertEqual((row['aggregation_numerator'], row['aggregation_denominator']), (2, 8))
        self.assertEqual((row['source_rows'], row['invalid_source_rows']), ([2, 5], [3, 4]))
        self.assertEqual((row['coverage'], row['value']), (.5, .25))

    def test_no_profile_or_unmatched_type_does_not_erase_zero(self):
        self.table(['at', 'pieces'], [[0, 0]])
        for codes, expected in [(None, 0), ([0], 0), ([False], 0), (['0'], None)]:
            if codes is not None:
                self.declare({'pieces': codes})
            result = build(self.windows('event_sum', column='pieces'))
            self.assertEqual(result['windows'][0]['value'], expected)
            self.assertEqual('field_profile' in result['sources'][0], codes is not None)
            if expected is None:
                self.assertEqual(result['windows'][0]['status'], 'unknown_total_due_to_invalid_values')

    def test_typed_xlsx_codes_and_eligibility_do_not_equate_numbers_and_booleans(self):
        self.table(['at', 'bin'], [[0, True], [.25, 1], [.5, False], [.75, 0]], '.xlsx')
        for choice, rowno in [(True, 2), (1, 3), (False, 4), (0, 5)]:
            self.source['where'] = {'bin': [choice]}
            self.assertEqual(profile(self.quality())['selected_rows'], 1)
            self.assertEqual(build(self.windows())['windows'][0]['source_rows'], [rowno])
        self.declare({'bin': [False, 1]})
        self.source['where'] = {'bin': [True, 0]}
        self.assertEqual(build(self.windows())['windows'][0]['source_rows'], [2, 5])
        for choice in (False, 1, 1.0):
            self.source['where'] = {'bin': [choice]}
            self.both_raise('declared missing')

    def test_bad_filter_types_fail_but_same_type_zero_events_remain_possible(self):
        for suffix in ('.csv', '.tsv', '.xlsx'):
            self.table(['at', 'bin'], [[0, 'blue']], suffix)
            for invalid in ([1], [True], [], [{}]):
                self.source['where'] = {'bin': invalid}
                self.both_raise('where')
            self.source['where'] = {'bin': ['orange']}
            self.assertEqual(profile(self.quality())['selected_rows'], 0)
            self.assertEqual(build(self.windows())['windows'][0]['value'], 0)
        self.table(['at', 'bin'], [[0, 1]], '.xlsx')
        self.source['where'] = {'bin': [True]}
        self.both_raise('type mismatch')
        self.source['where'] = {'bin': [True, None]}
        self.both_raise('type mismatch')
        self.table(['at', 'bin'], [], '.xlsx')
        self.source['where'] = {'bin': [True]}
        self.assertEqual(build(self.windows())['windows'][0]['value'], 0)

    def test_missing_timestamp_identity_and_key_keep_explicit_diagnostics(self):
        self.table(['at', 'bin', 'label'], [[0, 'a', '-'], [.2, '?', 'x'], [.4, 'a', '-'], [.6, 'a', 'x']])
        self.declare({'at': ['0.4'], 'bin': ['?'], 'label': ['-']})
        q = profile(self.quality(identity_columns=['bin'], key_columns=['label']))
        self.assertEqual((q['valid_time_rows'], q['missing_identity']['count']), (2, 1))
        group, = q['groups']
        self.assertEqual((group['missing_keys']['count'], group['duplicate_keys']['count']), (2, 0))
        self.assertEqual(group['invalid_times']['examples'], [{'source_row': 4}])
        self.assertEqual(group['forward_gaps']['status'], 'unavailable')
        with self.assertRaisesRegex(ValueError, 'at.*row 4'):
            build(self.windows())
        self.table(['at', 'until', 'pieces'], [[0, 1, 0]])
        self.declare({'until': ['1']})
        with self.assertRaisesRegex(ValueError, 'until.*row 2'):
            build(self.windows('interval_mean', column='pieces'))

    def test_binding_ambiguity_empty_binding_and_delimited_sheet_are_errors(self):
        for suffix in ('.csv', '.tsv'):
            self.table(['at', 'bin', 'location'], [], suffix)
            self.declare({'bin': ['?']}, {'bin': ['location']})
            self.both_raise('Ambiguous')
            self.declare({'absent': ['?']})
            self.both_raise('No field_profile')
            self.source['sheet'] = 'fake'
            self.both_raise('sheet')

    def test_profile_and_references_are_rechecked_after_scan(self):
        self.table(['at'], [[0]])
        for artifact in [self.reference, self.profile_path]:
            for call, arg in [(profile, self.quality), (build, self.windows)]:
                self.declare({'at': []})
                def altered(*args, **kwargs):
                    yield from table_rows(*args, **kwargs)
                    artifact.write_text('{}', encoding='utf-8')
                before = artifact.read_bytes()
                with patch('field_semantics.table_rows', altered), self.assertRaisesRegex(ValueError, 'changed'):
                    call(arg())
                artifact.write_bytes(before)

    def test_cli_protects_profile_and_reference_with_cwd_relative_paths(self):
        self.table(['at'], [[0]])
        self.declare({'at': []})
        self.source['path'] = 'inventory.csv'
        self.source['field_profile']['path'] = 'definitions/inventory.json'
        request = self.profile_path.parent / 'request.json'
        for script, data in [('build_windows.py', self.windows()), ('quality_profile.py', self.quality())]:
            request.write_text(json.dumps(data), encoding='utf-8')
            for output in [self.profile_path, self.reference, self.root / 'result.json']:
                protected = output.exists() and output != self.root / 'result.json'
                before = sha256(output) if protected else None
                done = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(Path(__file__).with_name(script)),
                                       '--request', str(request), '--output', str(output)],
                                      cwd=self.root, text=True, encoding='utf-8', capture_output=True)
                if protected:
                    self.assertNotEqual(done.returncode, 0)
                    self.assertIn('overwrite', done.stderr)
                    self.assertEqual(sha256(output), before)
                else:
                    self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == '__main__':
    unittest.main()
