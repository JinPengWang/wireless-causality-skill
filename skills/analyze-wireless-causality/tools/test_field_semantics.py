"""Synthetic field-binding contracts, independent of wireless case answers."""
import copy
import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from common import sha256
from field_semantics import inspect_fields


class FieldSemanticsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.reference = self.root / 'definitions.txt'
        self.reference.write_text('Reviewed synthetic field meaning.\n', encoding='utf-8')
        self.source = self.root / 'readings.csv'
        self.profile_path = self.root / 'profile.json'
        self.definition = {
            'schema_version': 1, 'id': 'synthetic-format-v1',
            'applicability': 'Synthetic export; actual device version is not inferred.',
            'references': [{'id': 'manual', 'path': self.reference.name, 'sha256': sha256(self.reference)}],
            'fields': [self.field('age', ['service_age', 'age_old'])],
        }

    def field(self, identity, columns):
        return {'id': identity, 'columns': columns, 'meaning': 'Reported completion age.',
                'unit': None, 'kind': 'reported value', 'direction': None,
                'time_support': 'Measurement window is version dependent.',
                'limitations': ['No physical unit or end-to-end meaning is inferred.'],
                'references': [{'id': 'manual', 'locator': 'line 1'}]}

    def request(self, headers, rows, definition=None, suffix='.csv'):
        self.source = self.root / ('readings' + suffix)
        with self.source.open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream, delimiter='\t' if suffix == '.tsv' else ',')
            writer.writerow(headers)
            writer.writerows(rows)
        self.profile_path.write_text(json.dumps(definition or self.definition), encoding='utf-8')
        return {'schema_version': 1, 'source': {'path': self.source.name},
                'profile': {'path': self.profile_path.name, 'sha256': sha256(self.profile_path)}}

    def inspect(self, request):
        return inspect_fields(request, self.root)

    def test_blank_sentinel_and_zero_remain_different(self):
        definition = copy.deepcopy(self.definition)
        definition['fields'][0]['missing_values'] = ['NA']
        request = self.request(['service_age', 'unmapped'], [['0', 'x'], ['', 'y'], ['NA', 'z']], definition)
        before = sha256(self.source)
        result = self.inspect(request)
        field = result['fields'][0]
        self.assertEqual(field['availability'], 'observed')
        self.assertEqual(field['coverage'], {'observed': 1, 'blank': 1, 'declared_missing': 1})
        self.assertEqual(field['source_rows'], [2])
        self.assertEqual(field['unresolved_aspects'], ['unit', 'direction'])
        self.assertEqual(result['unmapped_columns'], ['unmapped'])
        self.assertFalse(result['semantic_truth_verified_by_software'])
        self.assertEqual(sha256(self.source), before)

    def test_absent_empty_and_header_only_are_distinguished(self):
        definition = copy.deepcopy(self.definition)
        definition['fields'].append(self.field('other', ['not_here']))
        result = self.inspect(self.request(['service_age'], [['']], definition))
        self.assertEqual([x['availability'] for x in result['fields']], ['empty', 'missing'])
        result = self.inspect(self.request(['service_age'], [], definition))
        self.assertEqual(result['source']['columns'], ['service_age'])
        self.assertEqual(result['source']['rows'], 0)
        self.assertEqual(result['fields'][0]['availability'], 'empty')

    def test_one_explicit_alias_binds_but_two_are_ambiguous(self):
        result = self.inspect(self.request(['age_old'], [['9']]))
        self.assertEqual(result['fields'][0]['column'], 'age_old')
        result = self.inspect(self.request(['service_age', 'age_old'], [['9', '9']]))
        field = result['fields'][0]
        self.assertEqual(field['availability'], 'ambiguous')
        self.assertIsNone(field['column'])
        self.assertIsNone(field['coverage'])

    def test_names_are_exact_and_no_suffix_or_case_inference(self):
        result = self.inspect(self.request(['SERVICE_AGE', 'service_age_link'], [['0', '1']]))
        self.assertEqual(result['fields'][0]['availability'], 'missing')
        self.assertEqual(result['unmapped_columns'], ['SERVICE_AGE', 'service_age_link'])

    def test_tsv_different_names_and_declared_units_are_preserved(self):
        definition = copy.deepcopy(self.definition)
        definition['fields'][0].update(columns=['octets_done'], meaning='Bytes completed.', unit='byte',
                                       direction='observer to peer', derivation='Recorded; no conversion.')
        result = self.inspect(self.request(['octets_done'], [['4096']], definition, '.tsv'))
        field = result['fields'][0]
        self.assertEqual(field['unit'], 'byte')
        self.assertEqual(field['derivation'], 'Recorded; no conversion.')
        self.assertEqual(field['coverage']['observed'], 1)
        self.assertEqual(field['unresolved_aspects'], [])

    def test_profile_and_reference_tampering_fail(self):
        request = self.request(['service_age'], [['1']])
        self.profile_path.write_text('{}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'profile.*changed|changed.*profile'):
            self.inspect(request)
        request = self.request(['service_age'], [['1']])
        self.reference.write_text('changed', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'reference.*changed|changed.*reference'):
            self.inspect(request)

    def test_duplicate_bindings_or_unknown_reference_fail(self):
        definition = copy.deepcopy(self.definition)
        definition['fields'].append(self.field('other', ['service_age']))
        with self.assertRaisesRegex(ValueError, 'column.*multiple|multiple.*column'):
            self.inspect(self.request(['service_age'], [['1']], definition))
        definition = copy.deepcopy(self.definition)
        definition['fields'][0]['references'][0]['id'] = 'absent'
        with self.assertRaisesRegex(ValueError, 'reference'):
            self.inspect(self.request(['service_age'], [['1']], definition))

    def test_invalid_profiles_are_rejected_without_guessing(self):
        for mutate in [lambda d: d.update(schema_version=True),
                       lambda d: d['fields'][0].update(meaning='REPLACE_MEANING'),
                       lambda d: d['fields'][0].update(missing_values=[{}]),
                       lambda d: d['fields'][0].update(auto_convert=True),
                       lambda d: d['fields'][0].update(columns=[])]:
            definition = copy.deepcopy(self.definition)
            mutate(definition)
            with self.subTest(definition=definition), self.assertRaises(ValueError):
                self.inspect(self.request(['service_age'], [['1']], definition))

    def test_duplicate_headers_and_malformed_rows_fail(self):
        request = self.request(['service_age', 'service_age'], [['1', '2']])
        with self.assertRaisesRegex(ValueError, 'duplicate headers'):
            self.inspect(request)
        request = self.request(['service_age'], [['1', '2']])
        with self.assertRaisesRegex(ValueError, 'Column count mismatch'):
            self.inspect(request)

    def test_input_change_during_scan_is_rejected(self):
        request = self.request(['service_age'], [['1']])
        from common import table_rows as real_rows
        def changed(*args, **kwargs):
            yield from real_rows(*args, **kwargs)
            self.source.write_text('service_age\n9\n', encoding='utf-8')
        with patch('field_semantics.table_rows', changed):
            with self.assertRaisesRegex(ValueError, 'changed during'):
                self.inspect(request)

    def test_xlsx_header_only_and_typed_zero(self):
        import openpyxl
        request = self.request(['service_age'], [])
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.title = 'Typed'
        sheet.append(['service_age'])
        path = self.root / 'typed.xlsx'
        workbook.save(path)
        request['source'] = {'path': path.name, 'sheet': 'Typed'}
        self.assertEqual(self.inspect(request)['fields'][0]['availability'], 'empty')
        sheet.append([0])
        workbook.save(path)
        self.assertEqual(self.inspect(request)['fields'][0]['coverage']['observed'], 1)
        workbook.close()

    def test_cli_uses_request_relative_paths_and_protects_references(self):
        request = self.request(['service_age'], [['0']])
        request_path = self.root / 'request.json'
        request_path.write_text(json.dumps(request), encoding='utf-8')
        tool = Path(__file__).with_name('field_semantics.py')
        output = self.root / 'result.json'
        argv = [sys.executable, '-X', 'utf8', '-B', str(tool), '--request', str(request_path), '--output', str(output)]
        done = subprocess.run(argv, cwd=self.root.parent, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(output.read_text())['fields'][0]['coverage']['observed'], 1)
        before = sha256(self.reference)
        protected = self.root / 'definitions.json'
        self.reference.rename(protected)
        definition = copy.deepcopy(self.definition)
        definition['references'][0]['path'] = protected.name
        request = self.request(['service_age'], [['0']], definition)
        request_path.write_text(json.dumps(request), encoding='utf-8')
        done = subprocess.run(argv[:-1] + [str(protected)], capture_output=True, text=True, encoding='utf-8')
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(sha256(protected), before)


if __name__ == '__main__':
    unittest.main()
