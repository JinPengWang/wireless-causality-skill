"""Synthetic conveyor events only. No recording, field profile or reference is pre-existing."""
import copy
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from common import read_json, sha256, write_json
from control_log import build, main
from control_response import analyze
from investigation_io import run_analysis_cli


def source(path='events.csv'):
    return {'path': path, 'columns': {'unit_id': 'line', 'episode_id': 'lot', 'control': 'arm',
                                     'event': 'flag', 'time': 'tick'},
            'clock_id': 'plant', 'time_unit': 'ms', 'uncertainty': .5,
            'stage_map': {'J': 'degradation', 'I': 'input_available', 'Q': 'eligible',
                          'C': 'decision', 'X': 'effective', 'P': 'reported',
                          'F': 'recovery', 'L': 'deadline'},
            'mapping_basis': 'Synthetic conveyor event specification 4, clock table 1'}


class ControlLogTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.csv = self.root / 'events.csv'
        self.header = 'line,lot,arm,flag,tick\n'
        self.csv.write_text(self.header + 'a,001,lift,Q,0\na,001,lift,P,5\n', encoding='utf-8')
        self.spec = source()
        self.request = {'schema_version': 1, 'sources': [self.spec]}

    def build(self):
        return build(self.request, self.root)

    def result(self):
        return analyze({'schema_version': 1, 'data': {}}, self.build())

    def profile(self):
        folder = self.root / 'definitions'
        folder.mkdir()
        reference = folder / 'clock.json'
        profile = folder / 'events.json'
        write_json(reference, {'clock': 'Synthetic ms, 5 means absent'})
        write_json(profile, {
            'schema_version': 1, 'id': 'events', 'applicability': 'Synthetic conveyor',
            'references': [{'id': 'ref', 'path': 'clock.json', 'sha256': sha256(reference)}],
            'fields': [{'id': 'tick', 'columns': ['tick'], 'unit': 'ms', 'meaning': 'clock',
                        'kind': 'instant', 'direction': None, 'time_support': 'point',
                        'limitations': [], 'missing_values': ['5'],
                        'references': [{'id': 'ref', 'locator': '/clock'}]}]})
        self.spec['field_profile'] = {'path': 'definitions/events.json', 'sha256': sha256(profile)}
        return reference

    def cli(self, output, *args):
        path = self.root / 'request.json'
        write_json(path, self.request)
        with patch.object(sys, 'argv', ['control_log.py', '--request', str(path),
                                       '--output', str(output), *args]):
            main()
        return read_json(output)

    def test_report_is_not_execution_or_proof_of_absence(self):
        episode = self.build()['episodes'][0]
        self.assertEqual(episode['episode_id'], '001')
        self.assertEqual(set(episode['marks']), {'eligible', 'reported'})
        self.assertEqual(episode['marks']['eligible']['bounds_s'], [-.0005, .0005])
        self.assertNotIn('unseen_through', episode)
        self.assertNotIn('budgets', episode)
        row = self.result()['control_responses'][0]
        self.assertEqual(row['phases']['response'], {'status': 'missing_mark'})

    def test_disjoint_sources_group_actual_identities_and_keep_control_budgets_separate(self):
        self.csv.write_text(self.header + 'a,1,lift,Q,0\na,1,push,Q,0\nb,1,lift,Q,4\na,2,lift,J,-2\n'
                           'a,1,lift,C,3\na,1,lift,I,-1\na,1,lift,L,9\n', encoding='utf-8')
        bounds = self.root / 'limits.tsv'
        bounds.write_text('comment\nline\tlot\tarm\tflag\tlo\thi\tclock\n'
                          'a\t1\tlift\tX\t10000\t11000\tplant\n'
                          'a\t1\tpush\tX\t3000\t4000\tplant\n'
                          'a\t1\tlift\tF\t2000\t3100\tindependent\n', encoding='utf-8')
        other = source(bounds.name)
        other.pop('clock_id')
        other.pop('uncertainty')
        other['columns'].pop('time')
        other['columns'].update(time_lo='lo', time_hi='hi', clock_id='clock')
        other.update(header_row=2, time_unit='us')
        self.request['sources'].append(other)
        self.request['budgets'] = {k: {'response': {'limit_s': limit, 'basis': 'Synthetic target'}}
                                   for k, limit in [('lift', .008), ('push', .005)]}
        original = copy.deepcopy(self.request)
        result = self.result()
        self.assertEqual(original, self.request)
        self.assertEqual((result['n_declared_units'], result['n_episodes']), (2, 3))
        first, second, third, fourth = result['control_responses']
        self.assertEqual(first['phases']['response']['budget_status'], 'exceeded')
        self.assertEqual(first['context']['effective_to_recovery']['status'], 'different_clocks')
        self.assertEqual(first['context']['input_to_eligibility']['bounds_s'], [0., .002])
        self.assertEqual(first['marks']['effective']['bounds_s'], [.01, .011])
        self.assertIn('sources[1] row 3', first['marks']['effective']['evidence'])
        self.assertEqual(second['phases']['response']['budget_status'], 'within')
        self.assertEqual(third['phases']['response']['status'], 'missing_mark')
        self.assertEqual(set(fourth['marks']), {'degradation'})

    def test_selection_missing_codes_invalid_and_unmapped_are_auditable(self):
        self.profile()
        self.spec['where'] = {'line': ['a']}
        with self.csv.open('a', encoding='utf-8') as file:
            file.write('a,001,lift,U,10\nb,001,lift,X,22\na,001,lift,C,nan\na,,lift,X,12\n')
        data = self.build()
        audit, profile, ref = data['sources']
        self.assertEqual((profile['kind'], ref['kind']), ('field_profile', 'reference'))
        self.assertEqual((audit['scanned_rows'], audit['selected_rows'], audit['mapped_rows']), (6, 5, 1))
        self.assertEqual([x['row'] for x in audit['invalid_rows']], [3, 6, 7])
        self.assertEqual(audit['unmapped_rows'], [{'row': 4, 'event': 'U'}])
        self.assertEqual(audit['field_profile']['bindings']['tick']['selected']['declared_missing'], 1)
        self.assertEqual(set(data['episodes'][0]['marks']), {'eligible'})

    def test_xlsx_uses_the_selected_sheet_and_typed_where(self):
        import openpyxl
        book = openpyxl.Workbook()
        sheet = book.create_sheet('cycle')
        sheet.append(['line', 'lot', 'arm', 'flag', 'tick', 'active'])
        sheet.append(['x', 101, 'lift', 7, 88, True])
        sheet.append(['x', 102, 'lift', 7, 99, False])
        book.save(self.root / 'output.xlsx')
        book.close()
        self.spec.update(path='output.xlsx', sheet='cycle', where={'active': [True]}, stage_map={'7': 'eligible'})
        self.assertEqual([r['episode_id'] for r in self.build()['episodes']], ['101'])
        self.spec['where'] = {'active': [1]}
        with self.assertRaisesRegex(ValueError, 'type mismatch'):
            self.build()

    def test_mixed_clock_types_cannot_silently_align(self):
        import openpyxl
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.append(['line', 'lot', 'arm', 'flag', 'tick', 'clock'])
        sheet.append(['a', '1', 'lift', 'Q', 8, 1])
        sheet.append(['a', '1', 'lift', 'C', 9, '1'])
        book.save(self.root / 'mixed.xlsx')
        book.close()
        self.spec.pop('clock_id')
        self.spec['path'] = 'mixed.xlsx'
        self.spec['columns']['clock_id'] = 'clock'
        with self.assertRaisesRegex(ValueError, 'Ambiguous text/numeric clock_id'):
            self.build()

    def test_reversed_bounds_remain_invalid_and_missing(self):
        self.csv.write_text('line,lot,arm,flag,start,end\na,1,lift,Q,1,2\na,1,lift,C,4,3\n', encoding='utf-8')
        self.spec['columns'].pop('time')
        self.spec['columns'].update(time_lo='start', time_hi='end')
        data = self.build()
        self.assertEqual(data['episodes'][0]['marks']['eligible']['bounds_s'], [.0005, .0025])
        self.assertEqual(data['sources'][0]['invalid_rows'],
                         [{'row': 3, 'stage': 'decision', 'reason': 'Reversed time bounds'}])
        self.assertEqual(self.result()['control_responses'][0]['phases']['decision']['status'], 'missing_mark')

    def test_invalid_time_does_not_hide_a_duplicate_within_or_between_sources(self):
        for tick in ('3', 'bad'):
            with self.subTest(tick=tick):
                self.csv.write_text(self.header + f'a,1,lift,Q,{tick}\na,1,lift,Q,4\n', encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'Duplicate eligible.*row 2.*row 3'):
                    self.build()
        self.csv.write_text(self.header + 'a,1,lift,Q,0\n', encoding='utf-8')
        (self.root / 'duplicate.csv').write_text(self.header + 'a,1,lift,Q,9\n', encoding='utf-8')
        self.request['sources'].append(source('duplicate.csv'))
        with self.assertRaisesRegex(ValueError, 'Duplicate eligible'):
            self.build()
        self.request['sources'][1] = {**source(), 'stage_map': {'Q': 'decision'}}
        with self.assertRaisesRegex(ValueError, 'Overlapping'):
            self.build()

    def test_reject_ambiguous_mapping_and_unreviewed_limits(self):
        for mod in [{'clock_id': 'unknown'}, {'uncertainty': -1}, {'uncertainty': None},
                    {'stage_map': {'Q': 'unseen_through'}}, {'stage_map': {'reported': 'effective'}},
                    {'time_unit': 'ticks'},
                    {'columns': {**source()['columns'], 'time_lo': 'lo'}},
                    {'columns': {**source()['columns'], 'event': 'tick'}},
                    {'columns': {**source()['columns'], 'clock_id': 'source'}},
                    {'sha256': '0' * 64}, {'mapping_basis': 'TBD'}]:
            with self.subTest(mod=mod), self.assertRaises(ValueError):
                self.request['sources'] = [{**source(), **mod}]
                self.build()
        self.request['sources'] = [self.spec]
        self.spec.pop('uncertainty')
        with self.assertRaisesRegex(ValueError, 'explicit uncertainty'):
            self.build()
        self.spec['uncertainty'] = 0
        self.request['budgets'] = {'other': {'decision': {'limit_s': 1, 'basis': 'Test policy'}}}
        with self.assertRaisesRegex(ValueError, 'configured controls'):
            self.build()
        self.spec['where'] = {'line': ['absent']}
        with self.assertRaisesRegex(ValueError, 'No usable marks'):
            self.build()

    def test_decimal_time_precision_does_not_narrow_bound(self):
        self.csv.write_text(self.header + 'a,1,lift,Q,1700000000000000001\n', encoding='utf-8')
        self.spec.update(time_unit='ns', uncertainty=0)
        lo, hi = self.build()['episodes'][0]['marks']['eligible']['bounds_s']
        instant = Decimal('1700000000.000000001')
        self.assertLessEqual(Decimal(str(lo)), instant)
        self.assertGreaterEqual(Decimal(str(hi)), instant)

    def test_cli_diagnose_and_two_step_chain_preserve_artifacts(self):
        ref = self.profile()
        table_hash = sha256(self.csv)
        data_path = self.root / 'build' / 'data.json'
        data = self.cli(data_path)
        request = data['sources'][-1]
        self.assertEqual(request['sha256'], sha256(self.root / 'request.json'))
        self.assertEqual(sha256(Path(request['tools'][0]['path'])), request['tools'][0]['sha256'])
        result = self.cli(self.root / 'report.json', '--diagnose')
        self.assertEqual(result['configuration'], self.request)
        self.assertEqual(result['sources'][0]['sha256'], table_hash)
        self.assertIn('application_unobserved', result['review']['cases'][0]['cues'])
        self.assertTrue(result['inputs_unchanged'])
        self.assertIn('control_diagnosis.py', [Path(t['path']).name for t in result['provenance']['tools']])
        for output in (ref, self.root / 'request.json', self.root / 'definitions' / 'events.json'):
            with self.subTest(output=output), self.assertRaisesRegex(ValueError, 'overwrite'):
                self.cli(output, '--diagnose')
        followup = self.root / 'control_request.json'
        write_json(followup, {'schema_version': 1, 'data': {'path': 'build/data.json', 'sha256': sha256(data_path)}})
        argv = ['control_response.py', '--request', str(followup), '--output', str(self.root / 'again.json')]
        with patch.object(sys, 'argv', argv):
            second = run_analysis_cli(analyze, __file__, 'Synthetic controls')
            self.assertEqual(second['control_responses'], result['control_responses'])
            ref.write_text('{}', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'changed'):
                run_analysis_cli(analyze, __file__, 'Synthetic controls')
        self.assertEqual(sha256(self.csv), table_hash)


if __name__ == '__main__':
    unittest.main()
