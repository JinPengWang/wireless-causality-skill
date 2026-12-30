"""Synthetic checks of bounded event lookups against exhaustive scans."""
import math
import random
import unittest
from unittest.mock import patch

import event_analysis as events


def window(start, end, value, run='a', metric='level', coverage=1.):
    return {'run_id': run, 'entity': 'sensor', 'direction': 'input', 'condition': 'synthetic',
            'pair_id': run, 'metric': metric, 'unit': 'V', 'definition': 'Synthetic mean voltage',
            'start_s': start, 'end_s': end, 'value': value, 'coverage': coverage}


def request(anchors):
    return {'schema_version': 1, 'pre_interval_s': [-2., 0.], 'post_interval_s': [0., 4.],
            'events': [{'id': str(i), 'unit_id': 'subject', 'recordings': {'s': 'a'},
                        'anchor_s': anchor, 'anchor_uncertainty_s': 0., 'origin': 'external',
                        'evidence': 'Synthetic marker'} for i, anchor in enumerate(anchors)],
            'signals': [{'id': 's', 'metric': 'level', 'layer': 'sensor',
                         'relative_clock_uncertainty_s': 0., 'threshold': 2.,
                         'bad_direction': 'below', 'hold_s': 1.}]}


class EventIndexTests(unittest.TestCase):
    def test_cross_anchor_onset_uses_predecessor_outside_both_phases(self):
        spec = request([0.])
        spec.update(pre_interval_s=[-10., -7.], post_interval_s=[2., 4.])
        spec['signals'][0]['relative_clock_uncertainty_s'] = .25
        windows = [window(-7., -1., 0., run='b'), window(-1., 1., 1.), window(1., 3., 4.),
                   window(-10., -7., 4.), window(-7., -1., 0., metric='other'),
                   window(3.5, 4., 3.), window(-7., -1., 4.)]
        row, = events.analyze(spec, {'windows': windows})['event_signal_results']
        self.assertEqual(row['pre']['window_indices'], [3])
        self.assertEqual(row['post']['window_indices'], [5])
        self.assertEqual(row['post']['excluded_boundary_windows'], [2])
        self.assertEqual(row['response']['onset_window']['window_index'], 1)
        self.assertEqual(row['response']['lag_bounds_s'], [-1.25, 1.25])
        self.assertEqual(row['response']['gaps'], [[3., 3.5]])

    def test_rounding_overlap_keeps_strict_predecessor_and_decreasing_ends(self):
        t = 1.5
        tick = math.ulp(t)
        windows = [window(t-1., t, 0.), window(t, t+4*tick, 3.),
                   window(t, t+tick, 3.), window(t, t+1., 0.)]
        series = events._index_windows(events.validate_windows(windows))[('a', 'level')]
        candidates = series.candidates(t+2*tick, t+1.)
        self.assertIn(1, [i for i, _ in candidates])
        row, = events.analyze(request([t]), {'windows': windows})['event_signal_results']
        self.assertEqual(row['response']['onset_window']['window_index'], 3)
        self.assertTrue(row['response']['left_or_gap_censored'])
        self.assertIsNone(row['response']['lag_bounds_s'])

    def test_local_queries_do_not_clip_distant_windows(self):
        windows = [window(i, i+1, 4.) for i in range(-1000, 1000)]
        anchors = [-600., 5., 600.]
        with patch.object(events, 'clipped_window', wraps=events.clipped_window) as clip:
            results = events.analyze(request(anchors), {'windows': windows})
        for row in results['event_signal_results']:
            self.assertEqual(row['status'], 'executed')
            self.assertEqual(row['response']['status'], 'not_observed_in_followup')
        # At most two pre bins, four post bins, and two full follow-up scans.
        self.assertLessEqual(clip.call_count, len(anchors) * (2 + 4 + 2 * 4))

    def test_shuffled_gapped_series_match_exhaustive_scans(self):
        def predecessor(series, start):
            return next((r for _, r in reversed(series.rows) if r['start_s'] < start), None)

        rng = random.Random(1729)
        for base in (0., -100., 1e9):
            windows = [window(base+i*.1, base+(i+1)*.1, rng.choice([None, 1., 4., 4.]),
                              run=run, coverage=rng.choice([.5, 1., 1., 1.]))
                       for run in ('a', 'b') for i in range(-60, 60) if rng.random() > .1]
            rng.shuffle(windows)
            spec = request([base+rng.randint(-90, 90)*.1 for _ in range(25)])
            spec.update(pre_interval_s=[-.85, -.1], post_interval_s=[.3, 1.25])
            for event in spec['events']:
                event['recordings']['s'] = rng.choice(['a', 'b'])
                event['anchor_uncertainty_s'] = rng.choice([0., .01, None])
            spec['signals'][0]['hold_s'] = .08
            for policy, direction in [('uniform', 'below'), ('reject', 'above')]:
                spec['split_policy'] = policy
                spec['signals'][0]['bad_direction'] = direction
                with self.subTest(base=base, policy=policy):
                    indexed = events.analyze(spec, {'windows': windows})
                    with patch.object(events._WindowSeries, 'candidates', lambda s, a, b: s.rows), \
                            patch.object(events._WindowSeries, 'predecessor', predecessor):
                        exhaustive = events.analyze(spec, {'windows': windows})
                    self.assertEqual(indexed, exhaustive)


if __name__ == '__main__':
    unittest.main()
