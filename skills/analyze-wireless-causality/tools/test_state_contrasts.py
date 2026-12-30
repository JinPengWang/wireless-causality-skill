"""Synthetic storage telemetry with categorical states and separate service readings."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import openpyxl

from common import read_json, sha256, write_json
from evidence_model import specific_result
from state_contrasts import analyze, main


class StateContrastTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / 'store.csv'
        self.header = 'time,drive,tier,index,mode,latency,requests'
        self.cfg = {'schema_version': 1, 'source': {'path': self.path.name},
                    'series_columns': ['drive'], 'condition_columns': ['tier'],
                    'controls': ['index', 'mode'],
                    'time': {'column': 'time', 'scale': .01, 'max_gap_s': .1},
                    'outcome': {'column': 'latency', 'bad_direction': 'above', 'threshold': 5,
                                'unit': 'ms', 'definition': 'request delay', 'basis': 'test SLA',
                                'exposure_column': 'requests'}}

    def records(self, *rows):
        self.path.write_text('\n'.join([self.header, *rows]) + '\n', encoding='utf8')
        return analyze(self.cfg, self.root)

    def test_outcome_selected_contrary_cases_same_state(self):
        result = self.records('0,a,A,0,x,5,3', '10,a,A,0,x,6,3', '20,a,A,0,x,4,3',
                              '30,a,A,0,x,7,3', '40,a,A,1,x,8,3')
        self.assertEqual((result['n_onsets'], result['n_followed']), (2, 2))
        self.assertEqual(result['onsets'][0]['patterns']['index'], 'held')
        self.assertEqual(result['onsets'][1]['patterns']['index'], 'changed_by_followup')
        group, = result['same_state_comparisons']
        self.assertEqual(group['held'], {'back_in_range': [0]})
        self.assertEqual(group['changes'], [{'control': 'index', 'target': '1',
                                              'outcomes': {'still_adverse': [1]}}])
        self.assertEqual(result['onsets'][1]['prior']['row'], 4)
        self.assertEqual(result['onsets'][1]['followup']['row'], 6)

    def test_no_contrast_across_series_conditions_or_concurrent_changes(self):
        for end in ['30,b,A,0,x,3,3\n40,b,A,0,x,7,3\n50,b,A,1,x,8,3',
                    '30,a,B,0,x,3,3\n40,a,B,0,x,7,3\n50,a,B,1,x,8,3',
                    '30,a,A,1,y,3,3\n40,a,A,1,y,7,3\n50,a,A,0,y,8,3',
                    '30,a,A,0,x,3,3\n40,a,A,0,x,7,3\n50,a,A,1,y,8,3']:
            r = self.records('0,a,A,0,x,5,3', '10,a,A,0,x,6,3', '20,a,A,0,x,4,3', end)
            self.assertEqual(r['n_onsets'], 2)
            self.assertEqual(r['same_state_comparisons'], [])

    def test_interleaving_preserves_independent_tracks_and_condition_strata(self):
        result = self.records('0,d,C,0,x,1,8', '0,e,D,0,x,1,8', '1,e,D,1,x,9,8',
                              '1,d,C,1,x,9,8', '2,d,C,0,x,4,8', '2,e,D,0,x,4,8')
        self.assertEqual(result['n_series'], 2)
        self.assertEqual(len(result['state_contrasts'][0]['cells']), 2)
        second = result['onsets'][1]
        self.assertEqual(second['patterns']['index'], 'reverted')
        self.assertEqual([second[t]['row'] for t in ('prior','onset','followup')], [2, 5, 6])

    def test_gaps_do_not_turn_into_recoveries(self):
        for final, reason in [('22,a,A,0,x,4,3', 'time_gap'), ('20,a,B,0,x,4,3', 'condition_change'),
                              ('20,a,A,0,x,4,0', 'invalid_exposure'), ('20,a,A,0,x,,3', 'invalid_outcome'),
                              (',a,A,0,x,4,3', 'missing_time'), ('20,a,,0,x,4,3', 'missing_condition')]:
            with self.subTest(final=final):
                result = self.records('0,a,A,0,x,5,3', '10,a,A,0,x,6,3', final, '23,a,A,1,x,5,3')
                self.assertEqual(result['n_followed'], 0)
                self.assertEqual(result['onsets'][0]['followup_limit'], reason)
                self.assertEqual(result['onsets'][0]['patterns']['mode'], 'no_followup')

    def test_both_censoring_edges_and_reversed_bad_direction(self):
        self.cfg['outcome']['bad_direction'] = 'below'
        result = self.records('0,a,A,0,x,2,3', '1,a,A,0,x,5,3', '2,a,A,0,x,1,3')
        self.assertEqual(result['n_left_censored_adverse'], 1)
        self.assertEqual(result['n_onsets'], 1)
        self.assertEqual(result['onsets'][0]['followup_limit'], 'end_of_series')
        self.assertEqual(result['onsets'][0]['outcome'], 'unobserved')

    def test_partial_controls_are_not_claimed_constant(self):
        for code, expected in [('', 'state_missing'), ('N/A', 'state_unresolved')]:
            result = self.records(*[f'{i},a,A,0,{code},{v},3' for i,v in enumerate((3, 7, 4))])
            self.assertEqual(result['onsets'][0]['patterns'], {'index': 'held', 'mode': expected})
            self.assertEqual(result['state_contrasts'][0]['cells'][0]['other_states'], 'other_unknown')

    def test_no_implicit_order_or_implicit_series(self):
        for last in ['10,a,A,1,z,0,3', '5,a,A,1,z,0,3', '12,,A,1,z,0,3']:
            with self.assertRaises(ValueError):
                self.records('10,a,A,0,x,3,3', last)

    def test_long_clock_preserves_exact_text(self):
        self.cfg['time']['scale'] = 1e-9
        base = 1900000000000000000
        row, = self.records(*[f'{base+i},a,A,0,x,{v},3' for i,v in enumerate((3,7,2))])['onsets']
        self.assertEqual(row['onset']['decimal_time_s'], '1900000000.000000001')
        self.assertEqual(row['followup']['decimal_time_s'], '1900000000.000000002')

    def test_xlsx_boolean_is_distinct_from_numeric_state(self):
        book = openpyxl.Workbook()
        book.active.append(self.header.split(','))
        for i, latency in enumerate((1, 8, 4)):
            book.active.append([i, 'd', 'X', 1 if i < 2 else True, 'Y', latency, 7])
        book.save(self.root/'log.xlsx')
        book.close()
        self.cfg['source'] = {'path': 'log.xlsx'}
        row, = analyze(self.cfg, self.root)['onsets']
        self.assertEqual(row['patterns']['index'], 'changed_by_followup')

    def test_request_relative_profile_and_cli_protection(self):
        self.records('0,a,A,0,x,1,3', '10,a,A,0,x,7,3', '20,a,A,0,x,99,3')
        reference, profile, request, output = [self.root/(n+'.json') for n in ('def', 'profile', 'req', 'out')]
        write_json(reference, {'missing': '99'})
        write_json(profile, {'schema_version': 1, 'id': 'demo', 'applicability': 'test logs',
                           'references': [{'path': reference.name, 'sha256': sha256(reference), 'id': 'def'}],
                           'fields': [{'id': 'delay', 'meaning': 'test', 'columns': ['latency'], 'unit': 'ms',
                                       'direction': None, 'kind': None, 'time_support': None, 'limitations': [],
                                       'references': [{'id': 'def', 'locator': '/missing'}], 'missing_values': ['99']}]})
        self.cfg['source']['field_profile'] = {'path': profile.name, 'sha256': sha256(profile)}
        write_json(request, self.cfg)
        def run(target):
            with patch.object(sys, 'argv', ['states', '--request', str(request), '--output', str(target)]):
                main()
        run(output)
        data = read_json(output)
        self.assertEqual(data['onsets'][0]['followup_limit'], 'invalid_outcome')
        self.assertFalse(specific_result(output, {'type': 'json_pointer', 'pointer': '/onsets/0'}, {}))
        for src in (request, reference, profile):
            with self.assertRaisesRegex(ValueError, 'overwrite'):
                run(src)

    def test_empty_table_and_invalid_contracts(self):
        self.assertEqual(self.records()['onsets'], [])
        self.cfg['controls'] = ['latency']
        with self.assertRaisesRegex(ValueError, 'distinct'):
            self.records()
