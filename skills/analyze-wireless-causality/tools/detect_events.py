"""Detect threshold excursions with explicit recovery and censoring states."""
import argparse
import math
from common import (ensure_output_safe, expand_row_ranges, finite_number, read_json, same_time,
                    source_paths, validate_windows, write_json)


def detect(rows, threshold, bad_direction, min_duration_s, min_coverage, recovery_hold_s,
           *, allow_partial_coverage=False):
    threshold = finite_number(threshold, 'threshold')
    min_duration_s = finite_number(min_duration_s, 'min_duration_s', positive=True)
    recovery_hold_s = finite_number(recovery_hold_s, 'recovery_hold_s', positive=True)
    min_coverage = finite_number(min_coverage, 'min_coverage', positive=True)
    if type(allow_partial_coverage) is not bool:
        raise ValueError('allow_partial_coverage must be boolean')
    if bad_direction not in {'below', 'above'} or min_coverage > 1:
        raise ValueError('Invalid direction or coverage policy')
    rows = sorted(validate_windows(rows), key=lambda r: r['start_s'])
    if len({(r['run_id'], r['metric'], r['direction']) for r in rows}) != 1:
        raise ValueError('Select one run, metric and direction')
    def valid(row):
        if row['value'] is None or row['coverage'] < min_coverage:
            return False
        if allow_partial_coverage:
            return True
        # Strict mode: partial coverage does not locate the gap, so cannot establish continuity.
        return math.isclose(row['coverage'], 1., rel_tol=1e-9, abs_tol=1e-12)
    def bad(row):
        return valid(row) and (row['value'] < threshold if bad_direction == 'below' else row['value'] > threshold)
    def adjacent(left, right):
        return same_time(left['end_s'], right['start_s'])
    events, i = [], 0
    while i < len(rows):
        if not bad(rows[i]):
            i += 1
            continue
        first, j = i, i + 1
        while j < len(rows) and bad(rows[j]) and adjacent(rows[j - 1], rows[j]):
            j += 1
        start, end = rows[first]['start_s'], rows[j - 1]['end_s']
        duration = end - start
        if duration >= min_duration_s or same_time(duration, min_duration_s, max(abs(start), abs(end))):
            previous_ok = first > 0 and valid(rows[first - 1]) and not bad(rows[first - 1]) and adjacent(rows[first - 1], rows[first])
            first_acceptable = j < len(rows) and valid(rows[j]) and not bad(rows[j]) and adjacent(rows[j - 1], rows[j])
            k = j
            recovery, confirmed_at = None, None
            status, reason = 'right_censored', 'recording_ended_before_sustained_recovery'
            while k < len(rows):
                if not same_time(rows[k]['start_s'], end) or not valid(rows[k]):
                    status, reason = 'gap_censored', 'missing_or_partial_observation_breaks_continuity'
                    break
                if bad(rows[k]):
                    status, reason = 'interrupted_by_relapse', 'another_observed_excursion_before_recovery_hold'
                    break
                end = rows[k]['end_s']
                first_good = rows[j]['start_s']
                confirmed = end - first_good
                if confirmed >= recovery_hold_s or same_time(confirmed, recovery_hold_s, max(abs(first_good), abs(end))):
                    recovery, confirmed_at = rows[j]['start_s'], end
                    status, reason = 'observed', 'sustained_recovery_observed'
                    break
                k += 1
            integral = sum(abs(r['value'] - threshold) * (r['end_s'] - r['start_s']) for r in rows[first:j])
            finite_number(integral, 'integrated excursion')
            source_rows = sorted({n for r in rows[first:j] for n in expand_row_ranges(r.get('source_rows', []))})
            partial_included = sum(not math.isclose(r['coverage'], 1., rel_tol=1e-9, abs_tol=1e-12)
                                   for r in rows[first:j])
            event_record = {'run_id': rows[i]['run_id'], 'metric': rows[i]['metric'], 'direction': rows[i]['direction'],
                           'unit': rows[i]['unit'], 'integrated_excursion_unit': rows[i]['unit'] + '*s',
                           'start_s': rows[first]['start_s'], 'end_s': rows[j - 1]['end_s'], 'duration_s': duration,
                           'onset_observed': previous_ok, 'end_observed': first_acceptable,
                           'recovery_start_s': recovery,
                           'recovery_confirmed_at_s': confirmed_at, 'recovery_status': status,
                           'recovery_censored': status in {'right_censored', 'gap_censored'},
                           'recovery_followup_end_s': end, 'recovery_stop_reason': reason,
                           'threshold': threshold, 'threshold_direction': bad_direction,
                           'integrated_excursion': integral,
                           'source_rows': source_rows,
                           'source_windows': [{k: r.get(k) for k in ['start_s', 'end_s', 'source_path', 'source_sheet', 'source_rows']}
                                              for r in rows[first:j]],
                           'interpretation': 'A contiguous abnormal excursion. A relapse starts another excursion; only recovery_status=observed establishes sustained recovery.'}
            if allow_partial_coverage:
                event_record['continuity_mode'] = 'partial_coverage_threshold'
                event_record['partial_windows_included'] = partial_included
            events.append(event_record)
        i = j
    return events


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ['windows', 'run-id', 'metric', 'direction', 'output']:
        p.add_argument('--' + arg, required=True)
    p.add_argument('--threshold', type=float, required=True)
    p.add_argument('--bad-direction', choices=['above', 'below'], required=True)
    p.add_argument('--min-duration-s', type=float, required=True)
    p.add_argument('--recovery-hold-s', type=float, required=True)
    p.add_argument('--min-coverage', type=float, default=.8)
    p.add_argument('--allow-partial-coverage', action='store_true',
                   help='Allow windows with coverage >= min-coverage (rather than strictly 1.0) in continuity checks.')
    a = p.parse_args()
    q = read_json(a.windows)
    inputs = [a.windows] + source_paths(q)
    ensure_output_safe(a.output, inputs, '.json')
    rows = [r for r in q['windows'] if (r['run_id'], r['metric'], r['direction']) == (a.run_id, a.metric, a.direction)]
    events = detect(rows, a.threshold, a.bad_direction, a.min_duration_s, a.min_coverage, a.recovery_hold_s,
                    allow_partial_coverage=a.allow_partial_coverage)
    if a.allow_partial_coverage:
        partial_excluded = sum(
            0 < finite_number(r['coverage'], 'coverage') < a.min_coverage
            for r in rows
        )
    else:
        partial_excluded = sum(finite_number(r['coverage'], 'coverage') < 1 - 1e-9 for r in rows)
    policy = {'threshold': a.threshold, 'bad_direction': a.bad_direction,
              'min_duration_s': a.min_duration_s, 'min_coverage': a.min_coverage,
              'recovery_hold_s': a.recovery_hold_s,
              'continuity_mode': 'partial_coverage_threshold' if a.allow_partial_coverage else 'strict_full',
              'effective_min_coverage': a.min_coverage if a.allow_partial_coverage else 1.0}
    if not a.allow_partial_coverage and a.min_coverage < 1.0:
        policy['min_coverage_note'] = ('Strict continuity requires full window coverage (1.0); '
                                       'pass --allow-partial-coverage to evaluate windows down to min_coverage.')
    coverage_policy = (f'Allow windows with coverage >= {a.min_coverage} for duration and recovery checks; '
                       'gaps inside partial windows remain unlocated.'
                       if a.allow_partial_coverage else
                       'Require fully observed windows for duration and sustained recovery.')
    write_json(a.output, {'events': events, 'partial_windows_excluded_from_continuity': partial_excluded,
                         'coverage_policy': coverage_policy, 'policy': policy}, inputs)


if __name__ == '__main__':
    main()
