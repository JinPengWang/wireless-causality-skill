"""Unit tests for multi-step follow-up horizons and source encoding in state_contrasts."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import openpyxl

from common import read_json, sha256, write_json
from evidence_model import specific_result
from state_contrasts import analyze, main


class StateContrastsHorizonTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / 'telemetry.csv'
        self.header = 'time,link,scene,mcs,tx_mode,per,pkts'
        self.cfg = {
            'schema_version': 1,
            'source': {'path': self.path.name},
            'series_columns': ['link'],
            'condition_columns': ['scene'],
            'controls': ['mcs', 'tx_mode'],
            'time': {'column': 'time', 'scale': 0.1, 'max_gap_s': 1.0},
            'outcome': {
                'column': 'per',
                'bad_direction': 'above',
                'threshold': 5,
                'unit': '%',
                'definition': 'packet error rate',
                'basis': 'SLA threshold',
                'exposure_column': 'pkts',
            },
        }

    def run_rows(self, *rows, extra_cfg=None, encoding='utf-8'):
        self.path.write_text('\n'.join([self.header, *rows]) + '\n', encoding=encoding)
        cfg = dict(self.cfg)
        if extra_cfg:
            cfg.update(extra_cfg)
        return analyze(cfg, self.root)

    def test_default_and_explicit_single_step_preserve_legacy_output(self):
        rows = (
            '0,L1,S1,5,A,2,10',
            '10,L1,S1,5,A,9,10',
            '20,L1,S1,4,A,3,10',
        )
        default_res = self.run_rows(*rows)
        explicit_res = self.run_rows(*rows, extra_cfg={'followup_steps': 1, 'recovery_hold_steps': 1})
        self.assertNotIn('horizon_summary', default_res)
        self.assertNotIn('horizon_summary', explicit_res)
        self.assertNotIn('followup_window', default_res['onsets'][0])
        self.assertNotIn('followup_window', explicit_res['onsets'][0])
        self.assertEqual(default_res['onsets'], explicit_res['onsets'])
        self.assertEqual(default_res['state_contrasts'], explicit_res['state_contrasts'])
        self.assertEqual(default_res['same_state_comparisons'], explicit_res['same_state_comparisons'])
        self.assertEqual(default_res['scope'], explicit_res['scope'])

    def test_validation_rejects_invalid_horizon_hold_and_encoding(self):
        self.path.write_text(self.header + '\n', encoding='utf-8')
        invalid_requests = [
            {'followup_steps': 0},
            {'followup_steps': -2},
            {'followup_steps': True},
            {'followup_steps': False},
            {'followup_steps': 2.0},
            {'followup_steps': '3'},
            {'followup_steps': None},
            {'followup_steps': 3, 'recovery_hold_steps': 0},
            {'followup_steps': 3, 'recovery_hold_steps': -1},
            {'followup_steps': 3, 'recovery_hold_steps': True},
            {'followup_steps': 3, 'recovery_hold_steps': 4},
            {'recovery_hold_steps': 2},  # exceeds default followup_steps=1
            {'unknown_param': 1},
        ]
        for extra in invalid_requests:
            with self.subTest(extra=extra):
                cfg = {**self.cfg, **extra}
                with self.assertRaises(ValueError):
                    analyze(cfg, self.root)

        for bad_enc in ('', '   ', 123, True, None, 'TODO_ENCODING'):
            with self.subTest(bad_enc=bad_enc):
                cfg = {**self.cfg, 'source': {'path': self.path.name, 'encoding': bad_enc}}
                with self.assertRaises(ValueError):
                    analyze(cfg, self.root)

    def test_multistep_complete_window_sustained_recovery_and_control_summary(self):
        # Onset 0 (row 3, t=1.0): mcs changes 5->4 at step 2; per=[8, 3, 2, 7] -> first=2, sustained(2)=True
        # Onset 1 (row 8, t=6.0): controls held; per=[3, 8, 3, 8] -> first=1, sustained(2)=False
        # Onset 2 (row 13, t=11.0): controls held; per=[7, 2, 1, 9] -> first=2, sustained(2)=True
        rows = (
            # Series L1: Onset 0 at t=10 (1.0s)
            '0,L1,S1,5,A,2,10',
            '10,L1,S1,5,A,9,10',   # onset 0
            '20,L1,S1,5,A,8,10',   # step 1: adverse
            '30,L1,S1,4,A,3,10',   # step 2: mcs changed 5->4, recovered
            '40,L1,S1,4,A,2,10',   # step 3: recovered (sustained hold=2!)
            '50,L1,S1,3,A,7,10',   # step 4: adverse (new onset? wait: prior step3 was good -> onset 1!)
            # Use separate series L2 and L3 so onsets don't overlap in this test
            '0,L2,S1,5,A,2,10',
            '10,L2,S1,5,A,9,10',   # onset on L2
            '20,L2,S1,5,A,3,10',   # step 1: good
            '30,L2,S1,5,A,8,10',   # step 2: bad (relapse)
            '40,L2,S1,5,A,8,10',   # step 3: bad
            '50,L2,S1,5,A,8,10',   # step 4: bad
            '0,L3,S1,5,A,2,10',
            '10,L3,S1,5,A,9,10',   # onset on L3
            '20,L3,S1,5,A,7,10',   # step 1: bad
            '30,L3,S1,5,A,2,10',   # step 2: good
            '40,L3,S1,5,A,1,10',   # step 3: good (sustained hold=2)
            '50,L3,S1,5,A,1,10',   # step 4: good
        )
        # Replace step 4 of L1 with good so L1 has only 1 onset (clean 3-onset check)
        rows = rows[:5] + ('50,L1,S1,3,A,1,10',) + rows[6:]
        # Adjust L2 so step 2 relapse creates a censored onset? Let's keep L2 strictly 1 onset by keeping step 1 good, step 2 good? No, let's check:
        # In L2: step 1=good, step 2=bad triggers an extra onset on L2! Let's test single-step good -> bad cleanly with a dedicated onset test,
        # and here test 3 non-overlapping series:
        # L1: per=[8, 3, 2, 1], mcs changes 5->4 at step 2 -> changed, sustained=True at step 2
        # L2: per=[8, 8, 8, 3], held -> first_recovery_step=4, sustained(2)=False
        # L3: per=[7, 2, 1, 1], held -> first_recovery_step=2, sustained(2)=True
        rows = (
            '0,L1,S1,5,A,2,10',
            '10,L1,S1,5,A,9,10',
            '20,L1,S1,5,A,8,10',
            '30,L1,S1,4,A,3,10',
            '40,L1,S1,4,A,2,10',
            '50,L1,S1,3,A,1,10',
            '0,L2,S1,5,A,2,10',
            '10,L2,S1,5,A,9,10',
            '20,L2,S1,5,A,8,10',
            '30,L2,S1,5,A,8,10',
            '40,L2,S1,5,A,8,10',
            '50,L2,S1,5,A,3,10',
            '0,L3,S1,5,A,2,10',
            '10,L3,S1,5,A,9,10',
            '20,L3,S1,5,A,7,10',
            '30,L3,S1,5,A,2,10',
            '40,L3,S1,5,A,1,10',
            '50,L3,S1,5,A,1,10',
        )
        res = self.run_rows(*rows, extra_cfg={'followup_steps': 4, 'recovery_hold_steps': 2})
        json.dumps(res, allow_nan=False)
        self.assertEqual(res['n_onsets'], 3)
        self.assertEqual(res['n_followed'], 3)

        # Backward-compatible 1-step fields still exact
        self.assertEqual(res['onsets'][0]['outcome'], 'still_adverse')
        self.assertEqual(res['onsets'][0]['patterns'], {'mcs': 'held', 'tx_mode': 'held'})

        fw0 = res['onsets'][0]['followup_window']
        self.assertEqual(fw0['requested_steps'], 4)
        self.assertEqual(fw0['observed_steps'], 4)
        self.assertIsNone(fw0['truncated_reason'])
        self.assertFalse(fw0['window_censored'])
        self.assertEqual(fw0['first_recovery_step'], 2)
        self.assertTrue(fw0['sustained_recovery'])
        self.assertEqual(fw0['first_control_change'], {'mcs': {'step': 2, 'from_state': '5', 'to_state': '4'}})
        self.assertEqual([s['step'] for s in fw0['steps']], [1, 2, 3, 4])
        self.assertEqual([s['elapsed_from_onset_s'] for s in fw0['steps']], [1.0, 2.0, 3.0, 4.0])
        self.assertEqual(set(fw0['steps'][0].keys()),
                         {'step', 'row', 'time_s', 'elapsed_from_onset_s', 'value', 'adverse', 'states'})

        fw1 = res['onsets'][1]['followup_window']
        self.assertEqual(fw1['first_recovery_step'], 4)
        self.assertFalse(fw1['sustained_recovery'])
        self.assertEqual(fw1['first_control_change'], {})

        fw2 = res['onsets'][2]['followup_window']
        self.assertEqual(fw2['first_recovery_step'], 2)
        self.assertTrue(fw2['sustained_recovery'])
        self.assertEqual(fw2['first_control_change'], {})

        hs = res['horizon_summary']
        self.assertEqual(hs['followup_steps'], 4)
        self.assertEqual(hs['recovery_hold_steps'], 2)
        self.assertEqual(hs['n_onsets'], 3)
        self.assertEqual(hs['n_complete_windows'], 3)
        self.assertEqual(hs['n_censored_windows'], 0)
        self.assertEqual(hs['n_any_recovery'], 3)
        self.assertEqual(hs['n_sustained_recovery'], 2)
        self.assertEqual(hs['recovery_step_counts'], {'2': 2, '4': 1})
        self.assertEqual(hs['controls']['mcs'], {
            'changed_within_horizon': 1,
            'held_within_horizon': 2,
            'recovered_after_change': 1,
            'recovered_while_held': 1,
        })
        self.assertEqual(hs['controls']['tx_mode'], {
            'changed_within_horizon': 0,
            'held_within_horizon': 3,
            'recovered_after_change': 0,
            'recovered_while_held': 2,
        })

    def test_recovery_before_control_change_not_attributed_to_change(self):
        # Recovery already occurred at step 1 while mcs was still 5; mcs changed later at step 3.
        res = self.run_rows(
            '0,L1,S1,5,A,2,10',
            '10,L1,S1,5,A,9,10',
            '20,L1,S1,5,A,2,10',  # step 1: recovered BEFORE change
            '30,L1,S1,5,A,2,10',  # step 2: good
            '40,L1,S1,4,A,2,10',  # step 3: mcs changed AFTER recovery
            extra_cfg={'followup_steps': 3, 'recovery_hold_steps': 1},
        )
        fw = res['onsets'][0]['followup_window']
        self.assertEqual(fw['first_recovery_step'], 1)
        self.assertEqual(fw['first_control_change'], {'mcs': {'step': 3, 'from_state': '5', 'to_state': '4'}})
        self.assertEqual(res['horizon_summary']['controls']['mcs'], {
            'changed_within_horizon': 1,
            'held_within_horizon': 0,
            'recovered_after_change': 0,
            'recovered_while_held': 0,
        })

    def test_overlapping_onsets_and_simultaneous_truncation(self):
        # followup_steps=4; onset 0 at t=10, step1 good at t=20, onset 1 at t=30 (step 2 of onset 0),
        # t=40 good (step 3 of #0, step 1 of #1), t=50 good (step 4 of #0 complete, step 2 of #1),
        # t=80 time_gap (> 1.0s) truncates onset 1 with observed_steps=2!
        res = self.run_rows(
            '0,L1,S1,5,A,2,10',
            '10,L1,S1,5,A,9,10',   # onset 0
            '20,L1,S1,5,A,3,10',   # step 1 of #0
            '30,L1,S1,4,A,9,10',   # step 2 of #0 AND onset 1
            '40,L1,S1,4,A,3,10',   # step 3 of #0, step 1 of #1
            '50,L1,S1,4,A,2,10',   # step 4 of #0 (complete), step 2 of #1
            '80,L1,S1,4,A,1,10',   # time_gap (3.0s > 1.0s) truncates #1
            extra_cfg={'followup_steps': 4, 'recovery_hold_steps': 2},
        )
        self.assertEqual(res['n_onsets'], 2)
        fw0 = res['onsets'][0]['followup_window']
        fw1 = res['onsets'][1]['followup_window']
        self.assertFalse(fw0['window_censored'])
        self.assertEqual(fw0['observed_steps'], 4)
        self.assertEqual(fw0['first_recovery_step'], 1)
        self.assertTrue(fw0['sustained_recovery'])  # steps 3 & 4
        self.assertEqual(fw0['first_control_change'], {'mcs': {'step': 2, 'from_state': '5', 'to_state': '4'}})
        # Onset 0 had transient dip at step 1, control changed at step 2, sustained recovery started at step 3 >= 2
        self.assertEqual(res['horizon_summary']['controls']['mcs']['recovered_after_change'], 1)

        self.assertTrue(fw1['window_censored'])
        self.assertEqual(fw1['observed_steps'], 2)
        self.assertEqual(fw1['truncated_reason'], 'time_gap')
        self.assertTrue(fw1['sustained_recovery'])  # steps 1 & 2 both good
        self.assertEqual(res['horizon_summary']['n_complete_windows'], 1)
        self.assertEqual(res['horizon_summary']['n_censored_windows'], 1)

    def test_all_truncation_reasons_mid_window_and_immediate(self):
        cases = [
            ('35,L1,S1,5,A,2,10', 'time_gap'),
            ('30,L1,S2,5,A,2,10', 'condition_change'),
            ('30,L1,S1,5,A,,10', 'invalid_outcome'),
            ('30,L1,S1,5,A,2,0', 'invalid_exposure'),
            (',L1,S1,5,A,2,10', 'missing_time'),
            ('30,L1,,5,A,2,10', 'missing_condition'),
            (None, 'end_of_series'),
        ]
        for breaker, expected_reason in cases:
            with self.subTest(phase='mid_window', reason=expected_reason):
                rows = ['0,L1,S1,5,A,2,10', '10,L1,S1,5,A,9,10', '20,L1,S1,5,A,8,10']
                if breaker is not None:
                    rows.append(breaker)
                res = self.run_rows(*rows, extra_cfg={'followup_steps': 3, 'recovery_hold_steps': 1})
                fw = res['onsets'][0]['followup_window']
                self.assertEqual(fw['observed_steps'], 1)
                self.assertTrue(fw['window_censored'])
                self.assertEqual(fw['truncated_reason'], expected_reason)
                self.assertEqual(res['horizon_summary']['n_censored_windows'], 1)
                self.assertEqual(res['horizon_summary']['n_complete_windows'], 0)

        # Immediate truncation (0 observed steps) must not mark controls as held or changed
        for breaker, expected_reason in [
            ('25,L1,S1,5,A,2,10', 'time_gap'),
            ('20,L1,S1,5,A,,10', 'invalid_outcome'),
            (None, 'end_of_series'),
        ]:
            with self.subTest(phase='immediate', reason=expected_reason):
                rows = ['0,L1,S1,5,A,2,10', '10,L1,S1,5,A,9,10']
                if breaker is not None:
                    rows.append(breaker)
                res = self.run_rows(*rows, extra_cfg={'followup_steps': 3, 'recovery_hold_steps': 1})
                fw = res['onsets'][0]['followup_window']
                self.assertEqual(fw['observed_steps'], 0)
                self.assertTrue(fw['window_censored'])
                self.assertEqual(fw['truncated_reason'], expected_reason)
                self.assertEqual(res['onsets'][0]['followup_limit'], expected_reason)
                self.assertEqual(res['horizon_summary']['controls']['mcs'], {
                    'changed_within_horizon': 0,
                    'held_within_horizon': 0,
                    'recovered_after_change': 0,
                    'recovered_while_held': 0,
                })

    def test_missing_and_unresolved_states_in_multistep_window(self):
        # Step 1 has missing mcs ('') and unresolved tx_mode ('N/A'); step 2 changes mcs to '4' and keeps tx_mode 'A'.
        # mcs -> changed at step 2; tx_mode -> NOT changed and NOT held (because step 1 was unresolved!).
        res = self.run_rows(
            '0,L1,S1,5,A,2,10',
            '10,L1,S1,5,A,9,10',
            '20,L1,S1,,N/A,8,10',
            '30,L1,S1,4,A,2,10',
            extra_cfg={'followup_steps': 2, 'recovery_hold_steps': 1},
        )
        fw = res['onsets'][0]['followup_window']
        self.assertEqual(fw['first_control_change'], {'mcs': {'step': 2, 'from_state': '5', 'to_state': '4'}})
        self.assertEqual(res['horizon_summary']['controls']['mcs']['changed_within_horizon'], 1)
        self.assertEqual(res['horizon_summary']['controls']['tx_mode']['changed_within_horizon'], 0)
        self.assertEqual(res['horizon_summary']['controls']['tx_mode']['held_within_horizon'], 0)

        # Unresolved state at onset itself: ignored for first_control_change and not held
        res2 = self.run_rows(
            '0,L1,S1,5,A,2,10',
            '10,L1,S1,unknown,A,9,10',
            '20,L1,S1,4,A,2,10',
            '30,L1,S1,4,A,2,10',
            extra_cfg={'followup_steps': 2, 'recovery_hold_steps': 1},
        )
        self.assertNotIn('mcs', res2['onsets'][0]['followup_window']['first_control_change'])
        self.assertEqual(res2['horizon_summary']['controls']['mcs']['changed_within_horizon'], 0)
        self.assertEqual(res2['horizon_summary']['controls']['mcs']['held_within_horizon'], 0)

    def test_xlsx_boolean_vs_numeric_state_change_in_horizon(self):
        book = openpyxl.Workbook()
        book.active.append(self.header.split(','))
        book.active.append([0, 'L1', 'S1', 1, 'A', 2, 10])
        book.active.append([10, 'L1', 'S1', 1, 'A', 9, 10])
        book.active.append([20, 'L1', 'S1', 1, 'A', 8, 10])
        book.active.append([30, 'L1', 'S1', True, 'A', 2, 10])
        xlsx = self.root / 'log.xlsx'
        book.save(xlsx)
        book.close()
        cfg = {**self.cfg, 'source': {'path': xlsx.name}, 'followup_steps': 2}
        res = analyze(cfg, self.root)
        self.assertEqual(res['onsets'][0]['followup_window']['first_control_change'],
                         {'mcs': {'step': 2, 'from_state': 1, 'to_state': True}})

    def test_nanosecond_clock_elapsed_precision_and_interleaved_series(self):
        base = 1900000000000000000
        cfg = {
            **self.cfg,
            'time': {'column': 'time', 'scale': 1e-9, 'max_gap_s': 1e-8},
            'followup_steps': 2,
        }
        rows = (
            f'{base},L1,S1,5,A,2,10',
            f'{base},L2,S1,5,A,2,10',
            f'{base + 1},L1,S1,5,A,9,10',
            f'{base + 1},L2,S1,5,A,9,10',
            f'{base + 2},L2,S1,4,A,3,10',
            f'{base + 2},L1,S1,5,A,8,10',
            f'{base + 3},L1,S1,5,A,3,10',
            f'{base + 3},L2,S1,4,A,2,10',
        )
        self.path.write_text('\n'.join([self.header, *rows]) + '\n', encoding='utf-8')
        res = analyze(cfg, self.root)
        self.assertEqual(res['n_onsets'], 2)
        by_series = {e['series']['link']: e['followup_window'] for e in res['onsets']}
        self.assertAlmostEqual(by_series['L1']['steps'][0]['elapsed_from_onset_s'], 1e-9, places=18)
        self.assertAlmostEqual(by_series['L1']['steps'][1]['elapsed_from_onset_s'], 2e-9, places=18)
        self.assertEqual(by_series['L1']['first_recovery_step'], 2)
        self.assertEqual(by_series['L2']['first_recovery_step'], 1)
        self.assertEqual(by_series['L2']['first_control_change']['mcs']['to_state'], '4')

    def test_gb18030_encoded_csv_with_chinese_columns_and_values(self):
        csv_path = self.root / 'cn_sle.csv'
        content = '\n'.join([
            '时间,链路,场景,功率档位,调制,丢包率',
            '0,链路1,室内,低功率,QPSK,1',
            '10,链路1,室内,低功率,QPSK,8',
            '20,链路1,室内,高功率,QPSK,6',
            '30,链路1,室内,高功率,QPSK,2',
            '40,链路1,室内,高功率,QPSK,1',
        ]) + '\n'
        csv_path.write_bytes(content.encode('gb18030'))
        base_cfg = {
            'schema_version': 1,
            'source': {'path': csv_path.name},
            'series_columns': ['链路'],
            'condition_columns': ['场景'],
            'controls': ['功率档位', '调制'],
            'time': {'column': '时间', 'scale': 0.1, 'max_gap_s': 1.0},
            'outcome': {
                'column': '丢包率',
                'bad_direction': 'above',
                'threshold': 5,
                'unit': '%',
                'definition': '丢包率',
                'basis': '业务门限',
            },
            'followup_steps': 3,
            'recovery_hold_steps': 2,
        }
        # Without explicit encoding, default utf-8-sig fails cleanly
        with self.assertRaisesRegex(ValueError, 'encoding'):
            analyze(base_cfg, self.root)

        cfg = {**base_cfg, 'source': {'path': csv_path.name, 'encoding': 'gb18030'}}
        res = analyze(cfg, self.root)
        self.assertEqual(res['n_onsets'], 1)
        fw = res['onsets'][0]['followup_window']
        self.assertEqual(fw['observed_steps'], 3)
        self.assertTrue(fw['sustained_recovery'])
        self.assertEqual(fw['first_control_change'], {
            '功率档位': {'step': 1, 'from_state': '低功率', 'to_state': '高功率'}
        })
        self.assertEqual(res['horizon_summary']['controls']['功率档位']['recovered_after_change'], 1)

        # CLI end-to-end roundtrip with GB18030 + multi-step horizon remains non-validating descriptive evidence
        req_path = self.root / 'req.json'
        out_path = self.root / 'out.json'
        write_json(req_path, cfg)
        with patch.object(sys, 'argv', ['state_contrasts.py', '--request', str(req_path), '--output', str(out_path)]):
            main()
        cli_out = read_json(out_path)
        self.assertEqual(cli_out['horizon_summary']['n_sustained_recovery'], 1)
        self.assertFalse(specific_result(out_path, {'type': 'json_pointer', 'pointer': '/horizon_summary'}, {}))

    def test_empty_table_with_multistep_horizon(self):
        res = self.run_rows(extra_cfg={'followup_steps': 3, 'recovery_hold_steps': 2})
        self.assertEqual(res['onsets'], [])
        self.assertEqual(res['horizon_summary'], {
            'followup_steps': 3,
            'recovery_hold_steps': 2,
            'n_onsets': 0,
            'n_complete_windows': 0,
            'n_censored_windows': 0,
            'n_any_recovery': 0,
            'n_sustained_recovery': 0,
            'recovery_step_counts': {},
            'controls': {
                'mcs': {'changed_within_horizon': 0, 'held_within_horizon': 0,
                        'recovered_after_change': 0, 'recovered_while_held': 0},
                'tx_mode': {'changed_within_horizon': 0, 'held_within_horizon': 0,
                            'recovered_after_change': 0, 'recovered_while_held': 0},
            },
        })


if __name__ == '__main__':
    unittest.main(verbosity=2)
