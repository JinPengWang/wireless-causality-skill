"""Unit tests for large-pair Monte Carlo paired randomization, binned nonlinear, and binary outcome backends."""
import json
import math
import tempfile
import unittest
from pathlib import Path

from causal_analysis import BACKENDS, METHODS, analyze as causal
from common import write_json
from evidence_model import specific_result


def make_variables(specs):
    return {
        name: {
            'meaning': f'Synthetic {name}',
            'unit': unit,
            'time_scale': 'per window',
            'role': role,
            'derived_from': list(derived),
        }
        for name, unit, role, derived in specs
    }


def paired_request(n_pairs=20, effect=2.0, scale=1.0, mc_permutations=None, seed=None):
    records = []
    assigned = []
    for unit in range(n_pairs):
        for exposure in (0, 1):
            rec_id = f'r{unit}_{exposure}'
            assigned.append(rec_id)
            for t in range(4):
                y = (unit * 0.5 + exposure * effect) * scale
                records.append({
                    'recording_id': rec_id,
                    'unit_id': f'p{unit:02d}',
                    'time_s': float(t),
                    'values': {'treatment': exposure, 'outcome': y, 'context': unit},
                })
    design = {
        'type': 'randomized_paired',
        'assignment_unit': 'independent_pair',
        'assignment_model': 'independent_fair_pair_swaps',
        'analysis_set': 'complete_prespecified',
        'assigned_recording_ids': assigned,
        **{
            k: 'Documented synthetic pair randomization'
            for k in (
                'assignment_evidence', 'estimand', 'population', 'time_horizon',
                'carryover_assessment', 'interference_assessment', 'missingness_assessment',
            )
        },
    }
    if mc_permutations is not None:
        design['mc_permutations'] = mc_permutations
    if seed is not None:
        design['seed'] = seed
    request = {
        'schema_version': 1,
        'question': 'Evaluate randomized paired effect',
        'scope': 'Synthetic paired sessions',
        'independent_unit_definition': 'Independent randomized pair',
        'observation_weighting': 'equal_rows_within_recording',
        'variables': make_variables([
            ('treatment', '1', 'exposure', []),
            ('outcome', 'ms', 'outcome', []),
            ('context', '1', 'pre_exposure', []),
        ]),
        'analyses': [{
            'id': 'P1',
            'method': 'paired_contrast',
            'outcome': 'outcome',
            'exposure': 'treatment',
            'controls': ['context'],
            'control_rationale': {'context': 'Matched pair stratum'},
            'design': design,
            'assumptions': ['Independent fair coin swap per pair'],
        }],
        'multiplicity': {
            'method': 'holm',
            'rationale': 'Single primary randomized family',
            'families': {'primary': ['P1']},
        },
    }
    return request, {'schema_version': 1, 'records': records}


class PairedMonteCarloTests(unittest.TestCase):
    def test_methods_registry_exports_new_backends(self):
        self.assertIs(METHODS, BACKENDS)
        self.assertIn('binned_nonlinear_association', METHODS)
        self.assertIn('binary_outcome_association', METHODS)

    def test_exact_boundary_16_vs_17_pairs_and_negative_effect(self):
        # 16 pairs uses exact enumeration (2**16 = 65536) even without MC params
        req16, data16 = paired_request(n_pairs=16, effect=-3.0)
        res16 = causal(req16, data16)['analyses'][0]['result']
        self.assertEqual(res16['inference']['method'], 'exact independent-pair sign randomization')
        self.assertEqual(res16['inference']['permutations'], 65536)
        self.assertAlmostEqual(res16['p_value'], 2 / 65536)

        # 17 pairs without MC is unsupported; with MC executes two-sided test for negative effect
        req17_no, data17 = paired_request(n_pairs=17, effect=-3.0)
        self.assertEqual(causal(req17_no, data17)['analyses'][0]['result']['inference']['status'], 'unsupported')
        req17_mc, data17_mc = paired_request(n_pairs=17, effect=-3.0, mc_permutations=2000, seed=7)
        res17 = causal(req17_mc, data17_mc)['analyses'][0]['result']
        self.assertEqual(res17['inference']['status'], 'executed')
        self.assertAlmostEqual(res17['inference']['observed_stat'], -3.0)
        self.assertLess(res17['p_value'], 0.01)

    def test_exact_enumeration_unchanged_up_to_16_pairs(self):
        req, data = paired_request(n_pairs=4, effect=3.0)
        analysis = causal(req, data)['analyses'][0]
        self.assertEqual(analysis['status'], 'executed')
        res = analysis['result']
        self.assertEqual(res['claim_type'], 'intervention_effect')
        self.assertAlmostEqual(res['p_value'], 2 / 16)
        self.assertEqual(res['inference']['method'], 'exact independent-pair sign randomization')
        self.assertEqual(res['inference']['permutations'], 16)

    def test_over_16_pairs_without_explicit_mc_stays_unsupported(self):
        for mc_perm, seed in [(None, None), (2000, None), (None, 42)]:
            with self.subTest(mc_perm=mc_perm, seed=seed):
                req, data = paired_request(n_pairs=20, effect=2.0, mc_permutations=mc_perm, seed=seed)
                report = causal(req, data)
                analysis = report['analyses'][0]
                res = analysis['result']
                self.assertEqual(analysis['status'], 'partial')
                self.assertEqual(res['inference']['status'], 'unsupported')
                self.assertIsNone(res['p_value'])
                self.assertEqual(res['claim_type'], 'association')
                self.assertEqual(report['multiplicity']['results'][0]['status'], 'not_tested')

    def test_over_16_pairs_rejects_invalid_mc_parameters(self):
        bad_cases = [
            (999, 0),
            (200001, 0),
            (True, 0),
            (2000.0, 0),
            ('2000', 0),
            (2000, -1),
            (2000, True),
            (2000, 1.5),
            (2000, '7'),
        ]
        for mc_perm, seed in bad_cases:
            with self.subTest(mc_perm=mc_perm, seed=seed):
                req, data = paired_request(n_pairs=18, effect=2.0, mc_permutations=mc_perm, seed=seed)
                report = causal(req, data)
                self.assertEqual(report['analyses'][0]['status'], 'failed')
                self.assertTrue(report['has_execution_failures'])

    def test_over_16_pairs_mc_randomization_exact_contract_reproducible_and_scale_invariant(self):
        req1, data1 = paired_request(n_pairs=20, effect=5.0, scale=1.0, mc_permutations=5000, seed=12345)
        rep1 = causal(req1, data1)
        rep2 = causal(req1, data1)
        json.dumps(rep1, allow_nan=False)

        a1 = rep1['analyses'][0]
        res1 = a1['result']
        inf = res1['inference']
        self.assertEqual(a1['status'], 'executed')
        self.assertEqual(res1['claim_type'], 'intervention_effect')
        self.assertEqual(inf['status'], 'executed')
        self.assertEqual(inf['method'], 'monte_carlo_paired_randomization')
        self.assertFalse(inf['exact'])
        self.assertEqual(inf['n_pairs'], 20)
        self.assertEqual(inf['mc_permutations'], 5000)
        self.assertEqual(inf['seed'], 12345)
        self.assertAlmostEqual(inf['observed_stat'], 5.0)
        expected_p = (1 + inf['count_extreme']) / (1 + 5000)
        self.assertAlmostEqual(inf['p_value'], expected_p)
        self.assertAlmostEqual(res1['p_value'], expected_p)
        self.assertAlmostEqual(inf['monte_carlo_se'], math.sqrt(expected_p * (1 - expected_p) / 5000))
        self.assertLess(res1['p_value'], 0.01)
        self.assertFalse(inf['assumptions_verified_by_software'])
        # Exact reproducibility
        self.assertEqual(rep1['analyses'][0]['result']['inference'], rep2['analyses'][0]['result']['inference'])

        # Scale invariance across extreme magnitudes
        for scale in (1e-15, 1e9):
            with self.subTest(scale=scale):
                req_s, data_s = paired_request(n_pairs=20, effect=5.0, scale=scale, mc_permutations=5000, seed=12345)
                res_s = causal(req_s, data_s)['analyses'][0]['result']
                self.assertEqual(res_s['inference']['count_extreme'], inf['count_extreme'])
                self.assertEqual(res_s['p_value'], res1['p_value'])

        # Zero effect yields p = 1.0 and se = 0.0
        req_z, data_z = paired_request(n_pairs=20, effect=0.0, mc_permutations=1000, seed=0)
        res_z = causal(req_z, data_z)['analyses'][0]['result']
        self.assertEqual(res_z['inference']['count_extreme'], 1000)
        self.assertEqual(res_z['p_value'], 1.0)
        self.assertEqual(res_z['inference']['monte_carlo_se'], 0.0)

    def test_mc_randomization_respects_unresolved_prerequisites_and_holm_and_v3_gate(self):
        # Unresolved prerequisite blocks MC inference
        req_bad, data_bad = paired_request(n_pairs=18, effect=4.0, mc_permutations=2000, seed=9)
        req_bad['analyses'][0]['design']['assignment_evidence'] = 'unknown'
        res_bad = causal(req_bad, data_bad)['analyses'][0]['result']
        self.assertEqual(res_bad['inference']['status'], 'not_identified')
        self.assertIsNone(res_bad['p_value'])
        self.assertEqual(res_bad['claim_type'], 'association')

        # Holm multiplicity picks up MC p_value alongside a planned member
        req, data = paired_request(n_pairs=20, effect=5.0, mc_permutations=2000, seed=11)
        req['analyses'].append({**req['analyses'][0], 'id': 'P2', 'mode': 'plan'})
        req['multiplicity']['families']['primary'] = ['P1', 'P2']
        report = causal(req, data)
        p1 = report['analyses'][0]['result']['p_value']
        m1 = next(x for x in report['multiplicity']['results'] if x['analysis_id'] == 'P1')
        m2 = next(x for x in report['multiplicity']['results'] if x['analysis_id'] == 'P2')
        self.assertEqual(m1['status'], 'executed')
        self.assertAlmostEqual(m1['adjusted_p_value'], min(1.0, 2 * p1))
        self.assertEqual(m2['status'], 'not_tested')

        # Missing family raises ValueError
        req_nofam, data_nofam = paired_request(n_pairs=20, effect=5.0, mc_permutations=2000, seed=11)
        req_nofam['multiplicity'] = {'method': 'none', 'rationale': 'Forgot family', 'families': {}}
        with self.assertRaisesRegex(ValueError, 'test family'):
            causal(req_nofam, data_nofam)

        # Evidence model specific_result accepts MC p_value when executed
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'mc_result.json'
            write_json(path, report)
            self.assertTrue(specific_result(path, {'type': 'json_pointer', 'pointer': '/analyses/0/result/p_value'}, {}))


class BinnedNonlinearAssociationTests(unittest.TestCase):
    def _fixture(self, records, binning, controls=(), control_rationale=None, var_overrides=None):
        specs = [
            ('rssi', 'dBm', 'exposure', []),
            ('per', '%', 'outcome', []),
            ('tx_power', 'dBm', 'pre_exposure', []),
        ]
        variables = make_variables(specs)
        if var_overrides:
            for k, v in var_overrides.items():
                variables[k].update(v)
        task = {
            'id': 'B1',
            'method': 'binned_nonlinear_association',
            'outcome': 'per',
            'exposure': 'rssi',
            'controls': list(controls),
            'assumptions': ['Descriptive nonlinear binning within each recording'],
        }
        if binning is not None:
            task['binning'] = binning
        if control_rationale is not None:
            task['control_rationale'] = control_rationale
        req = {
            'schema_version': 1,
            'question': 'Characterize RSSI-to-PER cliff profile',
            'scope': 'Synthetic RF sweep',
            'independent_unit_definition': 'Separate sessions',
            'observation_weighting': 'equal_rows_within_recording',
            'variables': variables,
            'analyses': [task],
            'multiplicity': {'method': 'none', 'rationale': 'Descriptive profile only', 'families': {}},
        }
        return req, {'schema_version': 1, 'records': records}

    def test_edges_mode_cliff_and_saturation_with_out_of_range(self):
        # 2 independent units; wireless cliff: [-90,-80)->PER=40, [-80,-70)->PER=10, [-70,-60]->PER=0 (flat tail)
        # Plus one out-of-range point (-95 dBm) and one missing outcome
        records = []
        for u in range(2):
            pts = (
                [(-88, 38), (-85, 40), (-82, 42)]
                + [(-78, 8), (-75, 10), (-72, 12)]
                + [(-68, 0), (-65, 0), (-60, 0)]
                + [(-95, 90), (-74, None)]
            )
            for t, (x, y) in enumerate(pts):
                records.append({
                    'recording_id': f'rec{u}',
                    'unit_id': f'u{u}',
                    'time_s': float(t),
                    'values': {'rssi': x, 'per': y, 'tx_power': 10},
                })
        req, data = self._fixture(records, {'mode': 'edges', 'edges': [-90, -80, -70, -60], 'min_bin_rows': 3})
        report = causal(req, data)
        json.dumps(report, allow_nan=False)
        analysis = report['analyses'][0]
        self.assertEqual(analysis['status'], 'executed')
        res = analysis['result']
        self.assertEqual(res['claim_type'], 'association')
        self.assertNotIn('p_value', res)

        rec0 = res['recordings'][0]
        self.assertEqual(rec0['status'], 'executed')
        self.assertEqual(rec0['monotonicity'], 'decreasing')
        self.assertAlmostEqual(rec0['endpoint_delta'], -40.0)
        self.assertEqual(len(rec0['bins']), 3)
        self.assertEqual(rec0['bins'][0], {
            'bin_index': 0, 'lo': -90.0, 'hi': -80.0, 'n': 3,
            'exposure_mean': -85.0, 'outcome_mean': 40.0, 'outcome_median': 40.0,
            'outcome_min': 38.0, 'outcome_max': 42.0,
        })
        self.assertEqual(rec0['bins'][2]['hi'], -60.0)
        self.assertEqual(rec0['bins'][2]['n'], 3)  # right endpoint -60 included in last bin
        self.assertEqual(rec0['out_of_range_rows'], [9])  # -95 dBm row tracked explicitly
        self.assertEqual(rec0['excluded_rows'], [10])     # None outcome row tracked explicitly
        self.assertAlmostEqual(rec0['adjacent_slopes'][0]['slope'], -3.0)   # (10 - 40) / (-75 - -85)
        self.assertAlmostEqual(rec0['adjacent_slopes'][1]['slope'], -10.0 / (-64.33333333333333 - (-75.0)))
        self.assertAlmostEqual(res['summary']['equal_unit_mean'], -40.0)
        self.assertEqual(res['summary']['n_independent_units'], 2)

        # Cannot validate a v3 intervention claim
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'binned.json'
            write_json(path, report)
            self.assertFalse(specific_result(path, {'type': 'json_pointer', 'pointer': '/analyses/0/result/summary'}, {}))

    def test_quantiles_mode_and_all_monotonicity_states(self):
        shapes = {
            'increasing': [(i, float(i * 2)) for i in range(12)],
            'decreasing': [(i, float(30 - i * 2)) for i in range(12)],
            'non_monotonic': [(i, float((i - 5.5) ** 2)) for i in range(12)],
            'flat': [(i, 5.0) for i in range(12)],
        }
        for expected, pts in shapes.items():
            with self.subTest(expected=expected):
                records = [
                    {'recording_id': 'r0', 'unit_id': 'u0', 'time_s': float(t),
                     'values': {'rssi': float(x), 'per': y, 'tx_power': 0}}
                    for t, (x, y) in enumerate(pts)
                ]
                req, data = self._fixture(records, {'mode': 'quantiles', 'n_bins': 3, 'min_bin_rows': 3})
                rec = causal(req, data)['analyses'][0]['result']['recordings'][0]
                self.assertEqual(rec['status'], 'executed')
                self.assertEqual(rec['monotonicity'], expected)

        # Insufficient bins (min_bin_rows too high or constant exposure)
        for label, pts, min_rows in [
            ('sparse', [(i, float(i)) for i in range(4)], 3),
            ('constant_x', [(5.0, float(i)) for i in range(10)], 2),
        ]:
            with self.subTest(label=label):
                records = [
                    {'recording_id': 'r0', 'unit_id': 'u0', 'time_s': float(t),
                     'values': {'rssi': float(x), 'per': y, 'tx_power': 0}}
                    for t, (x, y) in enumerate(pts)
                ]
                req, data = self._fixture(records, {'mode': 'quantiles', 'n_bins': 3, 'min_bin_rows': min_rows})
                analysis = causal(req, data)['analyses'][0]
                self.assertEqual(analysis['status'], 'unsupported')
                rec = analysis['result']['recordings'][0]
                self.assertEqual(rec['monotonicity'], 'insufficient_bins')
                self.assertIsNone(rec['endpoint_delta'])

    def test_controls_rejection_prepare_guards_and_invalid_binning_configs(self):
        records = [
            {'recording_id': 'r0', 'unit_id': 'u0', 'time_s': float(i),
             'values': {'rssi': float(i), 'per': float(i), 'tx_power': float(i % 2)}}
            for i in range(10)
        ]
        # Non-empty controls rejected with Unsupported (never silently ignored), and supports explicit fallback
        req, data = self._fixture(
            records, {'mode': 'quantiles', 'n_bins': 3},
            controls=['tx_power'], control_rationale={'tx_power': 'Transmit power setting'},
        )
        analysis = causal(req, data)['analyses'][0]
        self.assertEqual(analysis['status'], 'unsupported')
        self.assertIn('unadjusted or pre-stratified', analysis['reason'])

        req['analyses'][0]['fallback'] = 'adjusted_association'
        fb = causal(req, data)['analyses'][0]
        self.assertEqual(fb['method'], 'adjusted_association')
        self.assertEqual([a['status'] for a in fb['attempts']], ['unsupported', 'executed'])

        # Deterministic derivation blocked by prepare()
        req_der, data_der = self._fixture(
            records, {'mode': 'quantiles', 'n_bins': 3},
            var_overrides={'per': {'derived_from': ['rssi']}},
        )
        self.assertEqual(causal(req_der, data_der)['analyses'][0]['status'], 'unsupported')

        # Mediator control blocked by prepare()
        req_med, data_med = self._fixture(
            records, {'mode': 'quantiles', 'n_bins': 3},
            controls=['tx_power'], control_rationale={'tx_power': 'Attempted adjustment'},
            var_overrides={'tx_power': {'role': 'mediator'}},
        )
        a_med = causal(req_med, data_med)['analyses'][0]
        self.assertEqual(a_med['status'], 'unsupported')
        self.assertIn('mediator', a_med['reason'])

        # Invalid binning configs fail loudly
        bad_configs = [
            None,
            {'mode': 'unknown'},
            {'mode': 'edges', 'edges': [0, 1]},                # < 3 edges
            {'mode': 'edges', 'edges': [0, 1, 1, 2]},          # not strictly increasing
            {'mode': 'edges', 'edges': [0, 2, 1]},             # decreasing
            {'mode': 'edges', 'edges': [0, 1, 2], 'n_bins': 2},  # unknown key
            {'mode': 'quantiles', 'n_bins': 1},                # < 2
            {'mode': 'quantiles', 'n_bins': 21},               # > 20
            {'mode': 'quantiles', 'n_bins': True},             # bool
            {'mode': 'quantiles', 'n_bins': 3, 'min_bin_rows': 0},
            {'mode': 'quantiles', 'n_bins': 3, 'min_bin_rows': True},
        ]
        for bad in bad_configs:
            with self.subTest(bad=bad):
                req_b, data_b = self._fixture(records, bad)
                self.assertEqual(causal(req_b, data_b)['analyses'][0]['status'], 'failed')


class BinaryOutcomeAssociationTests(unittest.TestCase):
    def _fixture(self, records, controls=(), control_rationale=None, var_overrides=None):
        specs = [
            ('high_retry', '1', 'exposure', []),
            ('stall_flag', '1', 'outcome', []),
            ('band', '1', 'pre_exposure', []),
            ('channel', '1', 'pre_exposure', []),
        ]
        variables = make_variables(specs)
        if var_overrides:
            for k, v in var_overrides.items():
                variables[k].update(v)
        task = {
            'id': 'BIN1',
            'method': 'binary_outcome_association',
            'outcome': 'stall_flag',
            'exposure': 'high_retry',
            'controls': list(controls),
            'assumptions': ['Descriptive binary symptom contrast within recordings'],
        }
        if control_rationale is not None:
            task['control_rationale'] = control_rationale
        req = {
            'schema_version': 1,
            'question': 'Compare audio stall rate under high vs low retry windows',
            'scope': 'Synthetic SLE audio sessions',
            'independent_unit_definition': 'Separate audio sessions',
            'observation_weighting': 'equal_rows_within_recording',
            'variables': variables,
            'analyses': [task],
            'multiplicity': {'method': 'none', 'rationale': 'Descriptive association only', 'families': {}},
        }
        return req, {'schema_version': 1, 'records': records}

    def test_unadjusted_risk_difference_risk_ratio_and_zero_baseline(self):
        records = []
        t = 0
        # rec0 (unit u0): exposed 6/10=0.6, unexposed 2/10=0.2 -> rd=0.4, rr=3.0
        for x, y_list in [(1, [1]*6 + [0]*4), (0, [1]*2 + [0]*8)]:
            for y in y_list:
                records.append({'recording_id': 'rec0', 'unit_id': 'u0', 'time_s': float(t),
                                'values': {'high_retry': x, 'stall_flag': y}})
                t += 1
        # rec1 (unit u1): exposed 3/10=0.3, unexposed 0/10=0.0 -> rd=0.3, rr=None
        for x, y_list in [(1, [1]*3 + [0]*7), (0, [0]*10)]:
            for y in y_list:
                records.append({'recording_id': 'rec1', 'unit_id': 'u1', 'time_s': float(t),
                                'values': {'high_retry': x, 'stall_flag': y}})
                t += 1
        req, data = self._fixture(records)
        report = causal(req, data)
        json.dumps(report, allow_nan=False)
        analysis = report['analyses'][0]
        self.assertEqual(analysis['status'], 'executed')
        res = analysis['result']
        self.assertEqual(res['claim_type'], 'association')
        self.assertNotIn('p_value', res)
        r0, r1 = res['recordings']
        self.assertEqual((r0['n_exposed'], r0['n_unexposed']), (10, 10))
        self.assertAlmostEqual(r0['rate_exposed'], 0.6)
        self.assertAlmostEqual(r0['rate_unexposed'], 0.2)
        self.assertAlmostEqual(r0['risk_difference'], 0.4)
        self.assertAlmostEqual(r0['risk_ratio'], 3.0)
        self.assertAlmostEqual(r1['risk_difference'], 0.3)
        self.assertIsNone(r1['risk_ratio'])
        self.assertAlmostEqual(res['summary']['equal_unit_mean'], 0.35)

    def test_single_arm_recording_unsupported(self):
        records = [
            {'recording_id': 'rec0', 'unit_id': 'u0', 'time_s': 0.0, 'values': {'high_retry': 1, 'stall_flag': 1}},
            {'recording_id': 'rec0', 'unit_id': 'u0', 'time_s': 1.0, 'values': {'high_retry': 0, 'stall_flag': 0}},
            {'recording_id': 'rec1', 'unit_id': 'u1', 'time_s': 0.0, 'values': {'high_retry': 1, 'stall_flag': 1}},
            {'recording_id': 'rec1', 'unit_id': 'u1', 'time_s': 1.0, 'values': {'high_retry': 1, 'stall_flag': 0}},
        ]
        req, data = self._fixture(records)
        analysis = causal(req, data)['analyses'][0]
        self.assertEqual(analysis['status'], 'partial')
        self.assertEqual(analysis['result']['recordings'][0]['status'], 'executed')
        self.assertEqual(analysis['result']['recordings'][1]['status'], 'unsupported')

    def test_rejects_nonbinary_outcome_or_exposure(self):
        # Non-0/1 outcome
        for bad_y in (0.5, 2, -1):
            with self.subTest(bad_y=bad_y):
                records = [
                    {'recording_id': 'r0', 'unit_id': 'u0', 'time_s': 0.0, 'values': {'high_retry': 1, 'stall_flag': bad_y}},
                    {'recording_id': 'r0', 'unit_id': 'u0', 'time_s': 1.0, 'values': {'high_retry': 0, 'stall_flag': 0}},
                ]
                req, data = self._fixture(records)
                a = causal(req, data)['analyses'][0]
                self.assertEqual(a['status'], 'unsupported')
                self.assertEqual(a['reason'], 'binary_outcome_association requires 0/1 outcome values')

        # Non-0/1 exposure
        for bad_x in (-75.0, 2, 0.25):
            with self.subTest(bad_x=bad_x):
                records = [
                    {'recording_id': 'r0', 'unit_id': 'u0', 'time_s': 0.0, 'values': {'high_retry': bad_x, 'stall_flag': 1}},
                    {'recording_id': 'r0', 'unit_id': 'u0', 'time_s': 1.0, 'values': {'high_retry': 0, 'stall_flag': 0}},
                ]
                req, data = self._fixture(records)
                a = causal(req, data)['analyses'][0]
                self.assertEqual(a['status'], 'unsupported')
                self.assertIn('binned_nonlinear_association', a['reason'])

    def test_stratified_mantel_haenszel_eliminates_simpsons_confounding_and_tracks_single_arm(self):
        # Stratum ('2.4G', 1): n1=10 (y1=1, r1=0.1), n0=90 (y0=9, r0=0.1) -> rd=0.0, w=9.0
        # Stratum ('5G', 2):   n1=90 (y1=72, r1=0.8), n0=10 (y0=8, r0=0.8) -> rd=0.0, w=9.0
        # Stratum ('6G', 3):   n1=3 (y1=3), n0=0 -> single-arm excluded!
        records = []
        idx = 0
        def add(band, ch, x, n, y_pos):
            nonlocal idx
            for i in range(n):
                records.append({
                    'recording_id': 'r0', 'unit_id': 'u0', 'time_s': float(idx),
                    'values': {'band': band, 'channel': ch, 'high_retry': x, 'stall_flag': 1 if i < y_pos else 0},
                })
                idx += 1
        add('2.4G', 1, 1, 10, 1)
        add('2.4G', 1, 0, 90, 9)
        add('5G', 2, 1, 90, 72)
        add('5G', 2, 0, 10, 8)
        single_arm_start = idx
        add('6G', 3, 1, 3, 3)

        req, data = self._fixture(
            records,
            controls=['band', 'channel'],
            control_rationale={'band': 'Operating band', 'channel': 'Channel index'},
        )
        res = causal(req, data)['analyses'][0]['result']
        rec = res['recordings'][0]
        self.assertEqual(rec['status'], 'executed')
        self.assertEqual(rec['stratification'], 'mantel_haenszel')
        self.assertEqual(rec['n_total_strata'], 3)
        self.assertEqual(rec['n_comparable_strata'], 2)
        self.assertEqual(rec['excluded_single_arm_rows'], [single_arm_start, single_arm_start + 1, single_arm_start + 2])
        self.assertAlmostEqual(rec['risk_difference'], 0.0)
        self.assertAlmostEqual(res['summary']['equal_unit_mean'], 0.0)

        # Unequal MH weights check:
        # Stratum 0: n1=2, y1=2 (r1=1.0), n0=2, y0=0 (r0=0.0) -> rd=1.0, w=1.0
        # Stratum 1: n1=6, y1=3 (r1=0.5), n0=3, y0=0 (r0=0.0) -> rd=0.5, w=18/9=2.0
        # MH RD = (1.0*1.0 + 2.0*0.5) / (1.0 + 2.0) = 2.0 / 3.0
        records2 = []
        t = 0
        for band, x, y in (
            [(0, 1, 1), (0, 1, 1), (0, 0, 0), (0, 0, 0)]
            + [(1, 1, 1)] * 3 + [(1, 1, 0)] * 3 + [(1, 0, 0)] * 3
        ):
            records2.append({'recording_id': 'r0', 'unit_id': 'u0', 'time_s': float(t),
                             'values': {'band': band, 'high_retry': x, 'stall_flag': y}})
            t += 1
        req2, data2 = self._fixture(records2, controls=['band'], control_rationale={'band': 'Discrete band'})
        rec2 = causal(req2, data2)['analyses'][0]['result']['recordings'][0]
        self.assertAlmostEqual(rec2['risk_difference'], 2.0 / 3.0)

    def test_stratified_cardinality_boundary_50_vs_51_and_no_comparable_strata(self):
        def make_n_strata(n_strata):
            rows = []
            t = 0
            for s in range(n_strata):
                rows.append({'recording_id': 'r0', 'unit_id': 'u0', 'time_s': float(t),
                             'values': {'band': s, 'high_retry': 1, 'stall_flag': 1}})
                t += 1
                rows.append({'recording_id': 'r0', 'unit_id': 'u0', 'time_s': float(t),
                             'values': {'band': s, 'high_retry': 0, 'stall_flag': 0}})
                t += 1
            return rows

        # 50 distinct strata -> allowed and executed
        req50, data50 = self._fixture(make_n_strata(50), controls=['band'], control_rationale={'band': 'Discrete'})
        a50 = causal(req50, data50)['analyses'][0]
        self.assertEqual(a50['status'], 'executed')
        self.assertEqual(a50['result']['recordings'][0]['n_total_strata'], 50)
        self.assertAlmostEqual(a50['result']['recordings'][0]['risk_difference'], 1.0)

        # 51 distinct strata -> rejected with Unsupported
        req51, data51 = self._fixture(make_n_strata(51), controls=['band'], control_rationale={'band': 'Continuous'})
        a51 = causal(req51, data51)['analyses'][0]
        self.assertEqual(a51['status'], 'unsupported')
        self.assertIn('50', a51['result']['recordings'][0]['reason'])

        # No comparable strata (stratum 0 only exposed, stratum 1 only unexposed)
        disjoint = [
            {'recording_id': 'r0', 'unit_id': 'u0', 'time_s': 0.0, 'values': {'band': 0, 'high_retry': 1, 'stall_flag': 1}},
            {'recording_id': 'r0', 'unit_id': 'u0', 'time_s': 1.0, 'values': {'band': 1, 'high_retry': 0, 'stall_flag': 0}},
        ]
        req_d, data_d = self._fixture(disjoint, controls=['band'], control_rationale={'band': 'Discrete'})
        a_d = causal(req_d, data_d)['analyses'][0]
        self.assertEqual(a_d['status'], 'unsupported')
        self.assertEqual(a_d['result']['recordings'][0]['n_comparable_strata'], 0)
        self.assertEqual(a_d['result']['recordings'][0]['excluded_single_arm_rows'], [0, 1])

    def test_prepare_guards_block_derivation_and_post_treatment_controls(self):
        records = [
            {'recording_id': 'r0', 'unit_id': 'u0', 'time_s': 0.0, 'values': {'band': 0, 'high_retry': 1, 'stall_flag': 1}},
            {'recording_id': 'r0', 'unit_id': 'u0', 'time_s': 1.0, 'values': {'band': 0, 'high_retry': 0, 'stall_flag': 0}},
        ]
        # Deterministic derivation
        req_der, data_der = self._fixture(records, var_overrides={'stall_flag': {'derived_from': ['high_retry']}})
        self.assertEqual(causal(req_der, data_der)['analyses'][0]['status'], 'unsupported')

        # Collider/post_treatment/mediator controls blocked
        for role in ('mediator', 'collider', 'post_treatment'):
            with self.subTest(role=role):
                req_r, data_r = self._fixture(
                    records, controls=['band'], control_rationale={'band': 'Invalid role test'},
                    var_overrides={'band': {'role': role}},
                )
                a = causal(req_r, data_r)['analyses'][0]
                self.assertEqual(a['status'], 'unsupported')
                self.assertIn(role, a['reason'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
