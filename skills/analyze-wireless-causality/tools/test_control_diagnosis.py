"""Engineering triage of synthetic response times, including contrary observations."""
import unittest
from control_response import analyze


def scenario(control='workers', **marks):
    observed = {k: {'clock_id': 'timer', 'bounds_s': list(v) if isinstance(v, tuple) else [v, v],
                    'evidence': 'synthetic batch record'} for k, v in marks.items()}
    return {'unit_id': 'trial', 'episode_id': 'one', 'control': control, 'marks': observed}


def review(*rows):
    return analyze({'schema_version': 1, 'data': {}}, {'schema_version': 1, 'episodes': list(rows)})['review']


class ControlDiagnosisTests(unittest.TestCase):
    def test_deadline_crossings_with_and_without_matching_evidence(self):
        for marks, expected in [
            (dict(eligible=7, decision=8, effective=9), 'late_at_eligibility'),
            (dict(eligible=3, decision=6, effective=7), 'crossed_during_decision'),
            (dict(decision=5, effective=6), 'crossed_during_actuation'),
            (dict(decision=(4, 7), effective=8), 'application_late_stage_open'),
            (dict(effective=(3, 5), recovery=7), 'recovery_late_after_timely_application'),
        ]:
            with self.subTest(case=marks):
                result = review(scenario(deadline=5, **marks))
                self.assertIn(expected, result['cases'][0]['cues'])
                self.assertIn(expected, result['guide'])

    def test_budgets_do_not_define_user_deadline(self):
        row = scenario(degradation=0, eligible=8, decision=9, effective=11, deadline=10, recovery=12)
        row['budgets'] = {'response': {'limit_s': 3, 'basis': 'test schedule'}}
        case = review(row)['cases'][0]
        self.assertEqual(case['policy']['response'], 'within')
        self.assertEqual(case['slack_s']['effective']['bounds_s'], [-1, -1])
        self.assertIn('crossed_during_actuation', case['cues'])
        self.assertIn('input_unobserved', case['cues'])
        self.assertNotIn('actuation_over_limit', case['cues'])

    def test_censored_absence_is_not_observed_application(self):
        row = scenario(eligible=1, deadline=2, reported=5)
        row['unseen_through'] = scenario(effective=4)['marks']
        row['budgets'] = {'response': {'limit_s': 2, 'basis': 'test schedule'}}
        case = review(row)['cases'][0]
        self.assertIn('response_over_limit', case['cues'])
        self.assertIn('no_application_by_deadline', case['cues'])
        self.assertIn('application_unobserved', case['cues'])
        self.assertEqual(case['slack_s']['effective']['status'], 'missing_mark')

    def test_no_order_requires_continuous_coverage_across_deadline(self):
        row = scenario(eligible=0, deadline=(1, 2))
        for end, present in [((1, 3), False), (2, True), (3, True)]:
            row['unseen_through'] = scenario(decision=end)['marks']
            self.assertEqual('no_decision_by_deadline' in review(row)['cases'][0]['cues'], present)
        row['unseen_through']['decision']['clock_id'] = 'unmapped'
        self.assertNotIn('no_decision_by_deadline', review(row)['cases'][0]['cues'])

    def test_ambiguous_clocks_and_straddling_time(self):
        row = scenario(decision=1, effective=(2, 3), recovery=5, deadline=2)
        row['marks']['recovery']['clock_id'] = 'remote'
        case = review(row)['cases'][0]
        self.assertEqual(case['slack_s']['recovery']['status'], 'different_clocks')
        self.assertEqual(case['slack_s']['effective']['status'], 'unresolved')
        self.assertNotIn('crossed_during_actuation', case['cues'])

    def test_preserve_counterexamples_and_count_units_across_repeated_episodes(self):
        early = scenario(effective=7, recovery=2, deadline=4)
        also = scenario('admission', decision=3)
        later = dict(scenario(effective=3, recovery=7, deadline=4), episode_id='two')
        invalid = dict(scenario(decision=9, effective=1, deadline=4), episode_id='three')
        result = review(early, also, later, invalid)
        self.assertEqual(result['cases'][0]['other_controls'], ['admission'])
        self.assertEqual(result['cases'][2]['other_controls'], [])
        self.assertEqual(result['cases'][3]['cues'], ['sequence_conflict'])
        group = result['by_control'][0]
        self.assertEqual((group['n_units'], group['n_records']), (1, 3))
        self.assertEqual(group['cue_support']['recovered_before_application']['response_indices'], [0])
        self.assertEqual(sum(cell['count'] for cell in group['deadline_pairs']), 2)
        self.assertEqual(result['cases'][2]['source_pointer'], '/control_responses/2')
