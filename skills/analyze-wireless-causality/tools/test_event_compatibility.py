"""Synthetic checks for shared thresholds and same-event contrast coverage."""
import unittest

from event_analysis import analyze


def signal(name, threshold=None):
    spec = {'id': name, 'layer': 'sensor', 'metric': 'level', 'relative_clock_uncertainty_s': None}
    if threshold is not None:
        spec.update(threshold=threshold, bad_direction='above', hold_s=1.)
    return spec


def event(name, unit, **recordings):
    return {'id': name, 'unit_id': unit, 'recordings': recordings, 'anchor_s': 0.,
            'anchor_uncertainty_s': 0., 'origin': 'external', 'evidence': 'Synthetic marker'}


def series(run, end=2., **metadata):
    return [{'run_id': run, 'entity': 'synthetic-sensor', 'direction': 'input',
             'condition': 'synthetic', 'pair_id': run, 'metric': 'level', 'unit': 'V',
             'kind': 'interval_mean', 'definition': 'Synthetic interval mean voltage',
             'start_s': left, 'end_s': right, 'value': value, 'coverage': 1., **metadata}
            for left, right, value in [(-2., 0., 1.), (0., end, 3.)] if right > left]


def run_events(signals, events, windows, post_start=0.):
    request = {'schema_version': 1, 'pre_interval_s': [-2., 0.], 'post_interval_s': [post_start, 2.],
               'signals': signals, 'events': events}
    return analyze(request, {'windows': windows})


class SharedThresholdTests(unittest.TestCase):
    def setUp(self):
        self.events = [event('first', 'A', probe='x'), event('second', 'B', probe='y')]

    def test_threshold_rejects_conflicting_mapped_series_in_either_order(self):
        for conflict in [{'unit': 'mV'}, {'direction': 'output'}, {'definition': 'Different level'},
                         {'kind': 'external_interval_mean'}, {'measurement_id': 'other'}]:
            for events in (self.events, self.events[::-1]):
                with self.subTest(conflict=conflict, first=events[0]['id']):
                    with self.assertRaisesRegex(ValueError, 'threshold.*probe.*separate signal'):
                        run_events([signal('probe', 2.)], events, series('x') + series('y', **conflict))

    def test_equivalent_reviewed_measurements_and_unmapped_series(self):
        windows = (series('x', measurement_id='voltage') +
                   series('y', kind='external_interval_mean', definition='Other source', measurement_id='voltage') +
                   series('unmapped', unit='mV'))
        result = run_events([signal('probe', 2.)], self.events, windows)
        self.assertEqual(result['n_units_with_threshold_followup'], 2)
        for row in result['event_signal_results']:
            self.assertEqual(row['response']['status'], 'observed_threshold_excursion')

    def test_separate_signal_thresholds_remain_independent(self):
        result = run_events([signal('first', 2.), signal('second', 2000.)],
                            [event('one', 'A', first='x', second='y')],
                            series('x') + series('y', direction='output', unit='mV'))
        self.assertEqual([r['response']['status'] for r in result['event_signal_results']],
                         ['observed_threshold_excursion', 'not_observed_in_followup'])

    def test_no_shared_threshold_keeps_separate_descriptive_entries(self):
        result = run_events([signal('probe')], self.events, series('x') + series('y', unit='mV'))
        self.assertEqual([r['unit'] for r in result['event_signal_results']], ['V', 'mV'])


class ContrastSupportTests(unittest.TestCase):
    def test_same_unit_different_events_do_not_supply_joint_contrast(self):
        result = run_events([signal('p'), signal('q')],
                            [event('one', 'A', p='x'), event('two', 'A', q='y')],
                            series('x') + series('y'))
        support = result['contrast_support']
        self.assertEqual(result['n_units_with_contrast'], 1)
        self.assertEqual([r['signal_id'] for r in support['by_signal']], ['p', 'q'])
        for row in support['by_signal']:
            self.assertEqual(row['n_units_with_complete_contrast'], 1)
            self.assertEqual(row['n_events_without_contrast'], 1)
        for row in support['by_event']:
            self.assertEqual(row['joint_contrast_status'], 'not_assessable')
            self.assertEqual(row['n_unassessable_signals'], 1)
        self.assertEqual(support['joint']['n_events_without_contrast'], 2)
        self.assertEqual(support['joint']['n_units_with_contrast'], 0)

    def test_repeated_units_count_once_per_supported_category(self):
        events = [event('one', 'A', p='x', q='y'), event('two', 'A', p='x', q='y'),
                  event('three', 'A', p='x', q='z'), event('four', 'B', p='s', q='t'),
                  event('five', 'C', p='u', q='v')]
        windows = (series('x') + series('y') + series('z', 1.) + series('s', 1.) +
                   series('t', 1.) + series('u') + series('v', 0.))
        result = run_events([signal('p'), signal('q')], events, windows)
        support = result['contrast_support']
        self.assertEqual(result['n_units_with_contrast'], 3)
        self.assertEqual(support['joint'], {
            'n_events_with_contrast': 4, 'n_events_with_complete_contrast': 2,
            'n_events_with_partial_contrast': 2, 'n_events_without_contrast': 1,
            'n_units_with_contrast': 2, 'n_units_with_complete_contrast': 1,
            'n_units_with_partial_contrast': 2})
        self.assertEqual(support['by_event'][2], {
            'event_id': 'three', 'unit_id': 'A', 'joint_contrast_status': 'partial',
            'n_complete_signals': 1, 'n_partial_signals': 1, 'n_unassessable_signals': 0})
        self.assertEqual(support['by_signal'][0]['n_units_with_complete_contrast'], 2)
        self.assertEqual(support['by_signal'][1]['n_units_with_complete_contrast'], 1)

    def test_contrast_coverage_is_independent_of_clock_and_followup(self):
        windows = series('x')
        windows[1]['start_s'] = 1.
        result = run_events([signal('p', 2.)], [event('one', 'A', p='x')], windows, post_start=1.)
        row, = result['event_signal_results']
        self.assertEqual(row['alignment_status'], 'unknown')
        self.assertEqual(row['response']['followup']['status'], 'partial')
        self.assertEqual(result['contrast_support']['joint']['n_units_with_complete_contrast'], 1)


if __name__ == '__main__':
    unittest.main()
