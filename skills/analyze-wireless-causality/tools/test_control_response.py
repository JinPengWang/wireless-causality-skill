"""Synthetic scheduling episodes, independent of field names and recording fixtures."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from common import read_json, sha256, write_json
from control_response import analyze, run_analysis_cli
from evidence_model import specific_result


def mark(low, high=None, clock='scheduler'):
    return {'bounds_s': [low, low if high is None else high],
            'clock_id': clock, 'evidence': 'synthetic scheduler trace, job A'}


def episode(**marks):
    return {'episode_id': 'batch-A', 'unit_id': 'trial-x', 'control': 'worker allocation',
            'marks': marks, 'budgets': {name: {'limit_s': limit, 'basis': 'test policy'}
                                      for name, limit in [('decision', .2), ('actuation', .5), ('response', .8)]}}


def result(*rows):
    return analyze({'schema_version': 1, 'data': {}}, {'schema_version': 1, 'episodes': list(rows)})


def response(row):
    return result(row)['control_responses'][0]


class TimingTests(unittest.TestCase):
    def test_distinguish_decision_actuation_and_service_deadline(self):
        row = episode(degradation=mark(-2, -1), eligible=mark(.1), decision=mark(.3),
                      effective=mark(.85, .89), deadline=mark(.7), recovery=mark(1.2))
        phases = response(row)['phases']
        self.assertEqual(phases['decision']['budget_status'], 'within')
        self.assertEqual(phases['actuation']['budget_status'], 'exceeded')
        self.assertEqual(phases['response']['budget_status'], 'within')
        self.assertEqual(phases['actuation']['bounds_s'], [.55, .59])
        self.assertEqual(response(row)['context']['action_slack']['bounds_s'], [-.19, -.15])
        self.assertEqual(response(row)['context']['recovery_slack']['bounds_s'], [-.5, -.5])

    def test_no_trigger_inferred_from_degradation_or_report(self):
        row = episode(degradation=mark(0), reported=mark(123))
        self.assertEqual(response(row)['phases']['response']['budget_status'], 'missing_mark')
        self.assertEqual(response(row)['context']['onset_to_effective']['status'], 'missing_mark')

    def test_unaligned_clock_does_not_block_local_durations(self):
        row = episode(eligible=mark(1), decision=mark(1.1), effective=mark(900, clock='observer'))
        phases = response(row)['phases']
        self.assertEqual(phases['decision']['budget_status'], 'within')
        self.assertEqual(phases['response']['budget_status'], 'different_clocks')
        self.assertNotIn('bounds_s', phases['actuation'])

    def test_ambiguous_order_and_limit(self):
        row = episode(eligible=mark(0, .2), decision=mark(.1, .15), effective=mark(.75, .9))
        phases = response(row)['phases']
        self.assertEqual(phases['decision']['budget_status'], 'order_unresolved')
        self.assertEqual(phases['response']['budget_status'], 'unresolved')
        self.assertEqual(phases['response']['bounds_s'], [.55, .9])
        self.assertEqual(phases['actuation']['budget_status'], 'exceeded')

    def test_conflicting_sequence_blocks_all_policy_calls(self):
        row = episode(eligible=mark(2), decision=mark(3), effective=mark(2.5))
        self.assertTrue(response(row)['sequence_conflicts'])
        for phase in response(row)['phases'].values():
            self.assertEqual(phase['budget_status'], 'inconsistent_sequence')

    def test_inclusive_absence_conflicts_with_application_at_last_instant(self):
        for applied, end in [(mark(.5, 1), mark(1)), (mark(1), mark(1, 2))]:
            row = episode(eligible=mark(0), effective=applied)
            row['unseen_through'] = {'decision': end}
            self.assertTrue(response(row)['sequence_conflicts'])
            self.assertEqual(response(row)['phases']['response']['budget_status'], 'inconsistent_sequence')
        row['marks']['effective'] = mark(.8, 1.1)
        self.assertFalse(response(row)['sequence_conflicts'])

    def test_input_availability_separate_from_eligibility(self):
        row = episode(degradation=mark(1), input_available=mark(1.2, 1.3), eligible=mark(1.4))
        context = response(row)['context']
        self.assertEqual(context['onset_to_input']['bounds_s'], [.2, .3])
        self.assertEqual(context['input_to_eligibility']['bounds_s'], [.1, .2])
        self.assertEqual(response(row)['phases']['response']['status'], 'missing_mark')

    def test_prior_recovery_is_counterevidence_and_no_implicit_budget(self):
        row = episode(eligible=mark(1), effective=mark(5), recovery=mark(2), reported=mark(8))
        del row['budgets']
        observed = response(row)
        self.assertEqual(observed['context']['effective_to_recovery']['end_relative_to_start'], 'before')
        self.assertEqual(observed['context']['effective_to_report']['bounds_s'], [3, 3])
        self.assertNotIn('budget_status', observed['phases']['response'])

    def test_budget_comparison_precedes_float_rounding(self):
        observed = episode(eligible=mark(.09999999999999999), decision=mark(.3))
        decision = response(observed)['phases']['decision']
        self.assertEqual(decision['budget_status'], 'exceeded')
        self.assertEqual(decision['decimal_bounds_s'][0], '0.20000000000000001')
        pending = episode(eligible=mark(.10000000000000002))
        pending['unseen_through'] = {'effective': mark(.9)}
        response_phase = response(pending)['phases']['response']
        self.assertEqual(response_phase['budget_status'], 'unresolved')
        self.assertEqual(response_phase['decimal_observed_for_at_least_s'], '0.79999999999999998')

    def test_censored_followup_does_not_invent_time_of_action(self):
        row = episode(eligible=mark(1, 1.1), decision=mark(1.5))
        row['unseen_through'] = {'effective': mark(1.9, 2)}
        phases = response(row)['phases']
        self.assertEqual(phases['response'], {'status': 'right_censored',
                         'observed_for_at_least_s': .8, 'budget_status': 'exceeded'})
        self.assertEqual(phases['actuation']['budget_status'], 'unresolved')
        self.assertEqual(response(row)['context']['effective_to_recovery']['status'], 'missing_mark')
        row['unseen_through'] = {'effective': mark(1.2)}
        self.assertEqual(response(row)['phases']['actuation']['status'], 'followup_unresolved')

    def test_repeated_control_episodes_preserve_units(self):
        a = episode(eligible=mark(1))
        b = dict(a, control='admission')
        c = dict(b, episode_id='batch-B')
        self.assertEqual(result(a, b, c)['n_episodes'], 2)
        self.assertEqual(result(c, b, a)['n_declared_units'], 1)
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            result(a, a)

    def test_no_silent_contract_repairs(self):
        base = episode(decision=mark(1))
        for bad in [mark(3, 2), mark(None), mark(True), mark('1'), mark(float('inf')),
                    mark(1, clock='unknown'), dict(mark(1), evidence='')]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                response(episode(effective=bad))
        for row in [episode(), episode(ready=mark(1)), dict(base, budgets={'response': {'limit_s': -1, 'basis': 'test'}}),
                    dict(base, unseen_through={'decision': mark(3)}),
                    dict(episode(reported=mark(1)), unseen_through={'effective': mark(3)})]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                response(row)

    def test_cli_hash_protection_and_descriptive_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, data, req, out = [root / f'{key}.json' for key in ('raw', 'data', 'request', 'timing')]
            write_json(source, {'simulated': True})
            write_json(data, {'schema_version': 1, 'episodes': [episode(eligible=mark(1), decision=mark(2))],
                              'sources': [{'path': source.name, 'sha256': sha256(source)}]})
            write_json(req, {'schema_version': 1, 'data': {'path': data.name, 'sha256': sha256(data)}})

            def run(target):
                with patch.object(sys, 'argv', ['timing', '--request', str(req), '--output', str(target)]):
                    run_analysis_cli(analyze, Path(__file__).with_name('control_response.py'), 'timing')

            run(out)
            self.assertTrue(read_json(out)['inputs_unchanged'])
            pointer = '/control_responses/0/phases/decision/bounds_s/0'
            self.assertFalse(specific_result(out, {'type': 'json_pointer', 'pointer': pointer}, {}))
            with self.assertRaisesRegex(ValueError, 'overwrite'):
                run(source)
            source.write_text(json.dumps({'changed': True}), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'changed'):
                run(out)
