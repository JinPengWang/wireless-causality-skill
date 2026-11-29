"""Summarize performance excursions across reviewed, comparable recordings."""
from collections import defaultdict
from math import fsum
from operator import gt, lt
from pathlib import Path
from statistics import median

from common import (finite_number, known_identity, measurement_signature, require_keys,
                    same_time, select_windows, validate_windows)
from compare_runs import summarize
from detect_events import detect


def select_examples(recordings):
    complete = []
    observed = []
    for i, recording in enumerate(recordings):
        for j, event in enumerate(recording['events']):
            candidate = (event['integrated_excursion'], i, j)
            observed.append(candidate)
            if event['onset_observed'] and event['recovery_status'] == 'observed':
                complete.append(candidate)

    candidates = complete or observed
    selection = {'candidate_events': len(candidates), 'complete_events': len(complete),
                 'typical': None, 'threshold_comparator': None}
    if not candidates:
        return selection
    center = median(severity for severity, _, _ in candidates)
    _, i, j = min(candidates, key=lambda x: (abs(x[0] - center), x[1], x[2]))
    case = recordings[i]
    selection['typical'] = {
        'run_id': case['run_id'], 'event_pointer': f'/recordings/{i}/events/{j}',
        'scope': 'complete_event' if complete else 'observed_excerpt',
        'median_candidate_integrated_excursion': center,
        'rule': 'Closest to the candidate event median by integrated excursion; ties by run ID then onset.',
    }
    if known_identity(case['pair_id']) and known_identity(case['condition']):
        for k, record in enumerate(recordings):
            if (record['pair_id'] == case['pair_id'] and record['condition'] == case['condition']
                    and record['status'] == 'no_threshold_crossing'
                    and same_time(record['analyzed_span_s'], case['analyzed_span_s'])):
                selection['threshold_comparator'] = {
                    'run_id': record['run_id'], 'recording_pointer': f'/recordings/{k}',
                    'rule': 'First recording by run ID with full window support, no crossing, and the same declared pair, condition and span duration.',
                    'scope': 'threshold_pattern_only',
                }
                break
    return selection


def analyze(request, data):
    fields = {'schema_version', 'metric', 'direction', 'threshold', 'threshold_basis',
              'bad_direction', 'min_duration_s', 'recovery_hold_s'}
    require_keys(request, fields, fields | {'data', 'run_ids'}, 'excursion request')
    if type(request['schema_version']) is not int or request['schema_version'] != 1:
        raise ValueError('Unsupported excursion request schema')
    for field in ('metric', 'direction'):
        if not isinstance(request[field], str) or not request[field].strip():
            raise ValueError(f'Provide the normalized {field}')
    if not known_identity(request['threshold_basis']):
        raise ValueError('Explain the basis of the threshold')
    # Do not infer trial timing, protocol, or the meaning of a threshold.
    threshold = finite_number(request['threshold'], 'threshold')
    minimum = finite_number(request['min_duration_s'], 'min_duration_s', positive=True)
    hold = finite_number(request['recovery_hold_s'], 'recovery_hold_s', positive=True)
    direction = request['bad_direction']
    if direction not in ('above', 'below'):
        raise ValueError('bad_direction must be above or below')
    is_bad = gt if direction == 'above' else lt

    windows = validate_windows(select_windows(data['windows'], request['metric'],
                                              request['direction'], request.get('run_ids')))
    signatures = {measurement_signature(row) for row in windows}
    if len(signatures) != 1:
        raise ValueError('Select one compatible measurement definition and unit')
    by_run = defaultdict(list)
    for row in windows:
        by_run[row['run_id']].append(row)

    recordings = []
    for summary in sorted(summarize(windows, min_coverage=1), key=lambda s: s['run_id']):
        rows = by_run[summary['run_id']]
        events = detect(rows, threshold, direction, minimum, 1, hold)
        observed = summary['valid_seconds']
        span = summary['analyzed_span_s']
        # Include short crossings in time below/above threshold, even when they
        # fail the minimum duration for counting a continuous excursion.
        bad_seconds = fsum(r['end_s'] - r['start_s'] for r in rows
                           if r['coverage'] == 1 and r['value'] is not None and is_bad(r['value'], threshold))
        if events:
            status = 'excursions_detected'
        elif not observed:
            status = 'unobserved'
        elif bad_seconds:
            status = 'crossings_without_qualified_excursion'
        elif summary['excluded_windows'] or not same_time(observed, span):
            status = 'no_crossing_in_partial_support'
        else:
            status = 'no_threshold_crossing'
        recordings.append({
            **summary, 'start_s': min(r['start_s'] for r in rows), 'end_s': max(r['end_s'] for r in rows),
            'status': status, 'unassessable_seconds': max(0., span - observed),
            'threshold_crossing_seconds': bad_seconds if observed else None,
            'threshold_crossing_fraction_of_valid_time': bad_seconds / observed if observed else None,
            'qualified_excursion_seconds': sum(event['duration_s'] for event in events) if observed else None,
            'events': events,
        })

    return {
        'schema_version': 1, 'configuration': request,
        'measurement_signature': list(next(iter(signatures))), 'recordings': recordings,
        'selection': select_examples(recordings), 'time_basis': 'source_relative',
        'coverage_policy': ('Require nonmissing values and 100% normalized window time support. '
                            'Gaps are unassessable; declared capture exposure is separate from event completeness.'),
    }


if __name__ == '__main__':
    from investigation_io import run_analysis_cli

    tools = Path(__file__).resolve().parent
    run_analysis_cli(analyze, __file__, __doc__,
                     dependencies=(tools / 'compare_runs.py', tools / 'detect_events.py'))
