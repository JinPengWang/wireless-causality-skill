"""Event-relative summaries across declared layers, retaining alignment uncertainty and gaps."""
import math
from bisect import bisect_left, bisect_right
from itertools import accumulate

from common import finite_number, known_identity, measurement_signature, require_keys, same_time, validate_windows


class _WindowSeries:
    """Time index for one validated recording/metric, retaining input indices."""

    def __init__(self, rows):
        rows.sort(key=lambda pair: pair[1]['start_s'])
        self.rows = rows
        self.starts = [row['start_s'] for _, row in rows]
        # Validation tolerates rounding overlap. Very short windows can then
        # have decreasing ends, so bisect their running maxima instead.
        self.max_ends = list(accumulate((row['end_s'] for _, row in rows), max))
        self.supports_means = all(row.get('kind', 'external_interval_mean') in
                                  {'interval_mean', 'external_interval_mean'} for _, row in rows)

    def candidates(self, start, end):
        # Only discard windows with no positive overlap. clipped_window still
        # applies the original tolerance at the supplied arithmetic scale.
        left = bisect_right(self.max_ends, start)
        right = bisect_left(self.starts, end)
        return self.rows[left:right]

    def predecessor(self, start):
        # The last strictly earlier bin may be outside both requested phases.
        pos = bisect_left(self.starts, start)
        return self.rows[pos-1][1] if pos else None

    def phase(self, anchor, interval, split_policy):
        start, end = anchor + interval[0], anchor + interval[1]
        return phase_summary(self.candidates(start, end), start, end, split_policy, anchor)


def _index_windows(windows):
    groups = {}
    for index, row in enumerate(windows):
        groups.setdefault((row['run_id'], row['metric']), []).append((index, row))
    return {key: _WindowSeries(rows) for key, rows in groups.items()}


def clipped_window(row, start, end, arithmetic_scale):
    left, right = row['start_s'], row['end_s']
    if ((left < start and same_time(right, start, arithmetic_scale))
            or (right > end and same_time(left, end, arithmetic_scale))):
        return None
    left, right = max(start, left), min(end, right)
    return (left, right) if right > left else None


def phase_summary(rows, start, end, split_policy='reject', arithmetic_scale=0.):
    if not math.isfinite(start) or not math.isfinite(end) or end <= start:
        raise ValueError('Phase endpoints are not distinguishable on the supplied time scale')
    selected, excluded, weights, terms = [], [], [], []
    unobserved = False
    for index, row in rows:
        bounds = clipped_window(row, start, end, arithmetic_scale)
        if bounds is None:
            continue
        if row['value'] is None or row['coverage'] < 1:
            unobserved = True
            continue
        crosses_start = row['start_s'] < start and not same_time(row['start_s'], start, arithmetic_scale)
        crosses_end = row['end_s'] > end and not same_time(row['end_s'], end, arithmetic_scale)
        if split_policy == 'reject' and (crosses_start or crosses_end):
            excluded.append(index)
            continue
        overlap = bounds[1] - bounds[0]
        weights.append(overlap)
        terms.append(row['value'] * overlap)
        selected.append(index)
    exposure = math.fsum(weights)
    requested = end - start
    coverage = min(1., exposure / requested)
    if exposure and not excluded and not unobserved and same_time(
            exposure, requested, max(abs(start), abs(end), abs(arithmetic_scale))):
        coverage = 1.
    return {'start_s': start, 'end_s': end, 'value': math.fsum(terms) / exposure if exposure else None,
            'observed_s': exposure, 'requested_s': requested,
            'coverage': coverage, 'window_indices': selected, 'excluded_boundary_windows': excluded,
            'split_policy': split_policy, 'within_window_allocation_assumption': 'uniform' if split_policy == 'uniform' else None,
            'weighting': 'overlap-duration mean of fully observed interval means; partial windows excluded'}


def threshold_followup(rows, start, end):
    """Audit the entire threshold horizon, independently of finding a first onset.

    Fully observed threshold bins contribute their clipped overlap. Missing or
    partial bins contribute no assessable exposure because its location is unknown.
    This preserves bin classification, without changing phase allocation policy.
    """
    cursor, observed, last_observed_end, gaps = start, 0., None, []
    for _, row in rows:
        bounds = clipped_window(row, start, end, start)
        if bounds is None or row['value'] is None or row['coverage'] < 1:
            continue
        left, right = bounds
        if left > cursor and not same_time(left, cursor):
            gaps.append([cursor, left])
        observed += max(0., right-max(left, cursor))
        cursor = max(cursor, right)
        last_observed_end = cursor
    close_end = same_time(cursor, end, start)
    if last_observed_end is None or (cursor < end and not close_end):
        gaps.append([cursor, end])
    # Normalize floating-point continuity in the same way as the onset scan.
    requested = end-start
    observed = requested if not gaps and last_observed_end is not None else min(requested, observed)
    followup = {'start_s': start, 'end_s': end,
                'status': 'unobserved' if last_observed_end is None else 'partial' if gaps else 'complete',
                'observed_s': observed, 'requested_s': requested, 'coverage': observed/requested,
                'last_observed_end_s': last_observed_end}
    return followup, gaps, last_observed_end is None or not close_end


def contrast_counts(observations):
    """Count event contrasts, deduplicating units within each support category."""
    complete = [unit for unit, status in observations if status == 'complete']
    partial = [unit for unit, status in observations if status == 'partial']
    supported = len(complete) + len(partial)
    return {'n_events_with_contrast': supported,
            'n_events_with_complete_contrast': len(complete),
            'n_events_with_partial_contrast': len(partial),
            'n_events_without_contrast': len(observations) - supported,
            'n_units_with_contrast': len(set(complete) | set(partial)),
            'n_units_with_complete_contrast': len(set(complete)),
            'n_units_with_partial_contrast': len(set(partial))}


def contrast_support(results):
    """Every requested event and signal has a row, including unsupported mappings."""
    signals, events = {}, {}
    for row in results:
        status = row['contrast_status']
        signals.setdefault(row['signal_id'], []).append((row['unit_id'], status))
        events.setdefault((row['event_id'], row['unit_id']), []).append(status)
    by_event, joint = [], []
    for (event_id, unit), statuses in events.items():
        complete = statuses.count('complete')
        partial = statuses.count('partial')
        missing = len(statuses) - complete - partial
        status = 'not_assessable' if missing else 'partial' if partial else 'complete'
        joint.append((unit, status))
        by_event.append({'event_id': event_id, 'unit_id': unit, 'joint_contrast_status': status,
                         'n_complete_signals': complete, 'n_partial_signals': partial,
                         'n_unassessable_signals': missing})
    return {'by_signal': [{'signal_id': key, **contrast_counts(rows)} for key, rows in signals.items()],
            'by_event': by_event, 'joint': contrast_counts(joint),
            'scope': ('Nominal pre/post coverage only. Joint support requires every requested signal on '
                      'the same event. Complete and partial unit counts can overlap across events.')}


def analyze(request, data):
    require_keys(request, ['schema_version', 'events', 'signals', 'pre_interval_s', 'post_interval_s'],
                 ['schema_version', 'data', 'events', 'signals', 'pre_interval_s', 'post_interval_s', 'split_policy'], 'event request')
    if type(request['schema_version']) is not int or request['schema_version'] != 1:
        raise ValueError('Unsupported event schema')
    split_policy = request.get('split_policy', 'reject')
    if split_policy not in {'reject', 'uniform'}:
        raise ValueError('split_policy must be reject or uniform')
    signal_ids = [s['id'] for s in request['signals']]
    if len(signal_ids) != len(set(signal_ids)):
        raise ValueError('Signal ids must be distinct')
    recording_units, threshold_contracts = {}, {}
    series_by_key = _index_windows(validate_windows(data['windows']))
    intervals = []
    for name in ('pre_interval_s', 'post_interval_s'):
        pair = request[name]
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError('Each relative phase interval needs two endpoints')
        pair = [finite_number(value, 'phase endpoint') for value in pair]
        if pair[1] <= pair[0]:
            raise ValueError('Phase interval must have positive duration')
        intervals.append(pair)
    pre, post = intervals
    if pre[1] > 0 or post[0] < 0:
        raise ValueError('Pre interval must precede zero and post interval must follow zero')
    if not isinstance(request['events'], list) or not request['events'] or not request['signals']:
        raise ValueError('Supply events and signals')
    ids, results = set(), []
    for event in request['events']:
        require_keys(event, ['id', 'unit_id', 'anchor_s', 'anchor_uncertainty_s', 'origin', 'evidence', 'recordings'],
                     ['id', 'unit_id', 'anchor_s', 'anchor_uncertainty_s', 'origin', 'evidence', 'recordings'], 'event')
        if not known_identity(event['id']) or event['id'] in ids or not known_identity(event['unit_id']):
            raise ValueError('Distinct event ids and actual independent units are required')
        ids.add(event['id'])
        if event['origin'] not in {'external', 'assumed', 'outcome_selected'} or not event['evidence']:
            raise ValueError('Declare anchor origin and evidence; events do not prove interventions')
        anchor = finite_number(event['anchor_s'], 'anchor_s')
        a_unc = event['anchor_uncertainty_s']
        if a_unc is not None:
            a_unc = finite_number(a_unc, 'anchor uncertainty')
            if a_unc < 0:
                raise ValueError('Anchor uncertainty cannot be negative')
        for run in event['recordings'].values():
            if recording_units.setdefault(run, event['unit_id']) != event['unit_id']:
                raise ValueError('A recording cannot change independent unit across events')
        for signal in request['signals']:
            require_keys(signal, ['id', 'layer', 'metric', 'relative_clock_uncertainty_s'],
                         ['id', 'layer', 'metric', 'relative_clock_uncertainty_s', 'threshold', 'bad_direction', 'hold_s'], 'signal')
            entry = {'event_id': event['id'], 'unit_id': event['unit_id'], 'signal_id': signal['id'],
                     'contrast_status': 'not_assessable',
                     'layer': signal['layer'], 'anchor_origin': event['origin'], 'anchor_evidence': event['evidence']}
            run_id = event['recordings'].get(signal['id'])
            metric = signal['metric']
            series = series_by_key.get((run_id, metric)) if isinstance(metric, str) else None
            if series is None:
                entry.update(status='unsupported', reason='No mapped recording/metric for this signal')
                results.append(entry)
                continue
            if not series.supports_means:
                entry.update(status='unsupported', reason='Event means require interval-mean semantics; adapt other estimands explicitly')
                results.append(entry)
                continue
            first = series.rows[0][1]
            if 'threshold' in signal:
                # validate_windows already enforces one measurement and direction per run/metric.
                contract = (measurement_signature(first), first['direction'])
                first_run, expected = threshold_contracts.setdefault(signal['id'], (run_id, contract))
                if contract != expected:
                    raise ValueError(
                        f"Shared threshold for signal {signal['id']!r} requires matching measurement definition, "
                        f"unit and direction across recordings {first_run!r} and {run_id!r}. "
                        "Normalize compatible measurements upstream or use separate signal IDs and thresholds.")
            clock = signal['relative_clock_uncertainty_s']
            if clock is not None:
                clock = finite_number(clock, 'clock uncertainty')
                if clock < 0:
                    raise ValueError('Clock uncertainty cannot be negative')
            uncertainty = None if clock is None or a_unc is None else float(clock + a_unc)
            # All mapped signals must already use the declared common anchor coordinate.
            before = series.phase(anchor, pre, split_policy)
            after = series.phase(anchor, post, split_policy)
            phase_order = uncertainty is not None and pre[1] <= -uncertainty and post[0] >= uncertainty
            delta = after['value'] - before['value'] if before['value'] is not None and after['value'] is not None else None
            if delta is None:
                interpretation = 'Pre/post contrast not assessable on the observed support'
            else:
                entry['contrast_status'] = 'complete' if before['coverage'] == after['coverage'] == 1. else 'partial'
                interpretation = ('event-relative descriptive contrast' if phase_order
                                  else 'nominal alignment only; phase ordering not established')
            entry.update(recording_id=run_id, metric=metric, unit=first['unit'],
                         direction=first['direction'], pre=before, post=after,
                         delta=delta,
                         alignment_status='bounded' if uncertainty is not None else 'unknown',
                         combined_uncertainty_s=uncertainty, phases_separated_from_uncertain_anchor=phase_order,
                         interpretation=interpretation)
            followup_status = None
            if 'threshold' in signal:
                threshold = finite_number(signal['threshold'], 'threshold')
                direction = signal.get('bad_direction')
                hold = finite_number(signal.get('hold_s'), 'hold_s', positive=True)
                if direction not in {'below', 'above'}:
                    raise ValueError('bad_direction must be below or above')
                horizon = anchor + post[1]
                rows = series.candidates(anchor, horizon)
                followup, gaps, right_censored = threshold_followup(rows, anchor, horizon)
                followup_status = followup['status']
                candidate, previous_end, onset = None, None, None
                for index, row in rows:
                    bounds = clipped_window(row, anchor, horizon, anchor)
                    if bounds is None:
                        continue
                    continuous = previous_end is not None and same_time(row['start_s'], previous_end)
                    if not continuous:
                        candidate = None
                    previous_end = row['end_s']
                    if row['value'] is None or row['coverage'] < 1:
                        candidate = None
                        continue
                    bad = row['value'] < threshold if direction == 'below' else row['value'] > threshold
                    if not bad:
                        candidate = None
                        continue
                    if candidate is None:
                        candidate = (index, row)
                    start = max(anchor, candidate[1]['start_s'])
                    confirmed_end = bounds[1]
                    duration = confirmed_end - start
                    if duration >= hold or same_time(duration, hold, max(abs(start), abs(confirmed_end))):
                        onset = {'window_index': candidate[0], 'window_start_s': candidate[1]['start_s'],
                                 'window_end_s': candidate[1]['end_s'], 'confirmed_at_s': confirmed_end}
                        break
                response = {'status': 'observed_threshold_excursion' if onset else
                                     'not_assessable' if followup['status'] == 'unobserved' else 'not_observed_in_followup',
                            'gaps': gaps, 'onset_window': onset, 'lag_bounds_s': None,
                            'followup': followup, 'right_censored': right_censored,
                            'scope': 'First sustained threshold excursion in observed follow-up; not necessarily a response to the anchor.'}
                prior = series.predecessor(onset['window_start_s']) if onset else None
                prior_bad = (prior is None or not same_time(prior['end_s'], onset['window_start_s'])
                             or prior['value'] is None or prior['coverage'] < 1
                             or (prior['value'] < threshold if direction == 'below' else prior['value'] > threshold))
                onset_gaps = [gap for gap in gaps if not onset or gap[0] < onset['window_start_s']]
                response['left_or_gap_censored'] = bool(prior_bad or onset_gaps)
                response['timing_meaning'] = 'Threshold-bin timing only, not a measured physical response onset'
                if onset and uncertainty is not None and not response['left_or_gap_censored']:
                    lag_start, lag_end = [0. if same_time(onset[key], anchor) else onset[key] - anchor
                                          for key in ('window_start_s', 'window_end_s')]
                    response['lag_bounds_s'] = [lag_start - uncertainty, lag_end + uncertainty]
                    response['strictly_after_anchor'] = response['lag_bounds_s'][0] > 0 and not onset_gaps
                else:
                    response['strictly_after_anchor'] = None
                entry['response'] = response
            if entry['contrast_status'] == 'complete' and followup_status in {None, 'complete'}:
                entry['status'] = 'executed'
            elif before['observed_s'] or after['observed_s'] or followup_status in {'partial', 'complete'}:
                entry['status'] = 'partial'
            else:
                entry.update(status='unsupported', reason='No usable observations in the requested phases or follow-up')
            results.append(entry)
    declared_units = len({e['unit_id'] for e in request['events']})
    return {'schema_version': 1, 'configuration': request, 'event_signal_results': results,
            'contrast_support': contrast_support(results),
            'n_independent_units': declared_units, 'n_declared_independent_units': declared_units,
            'n_units_with_contrast': len({r['unit_id'] for r in results if r['contrast_status'] != 'not_assessable'}),
            'n_units_with_threshold_followup': len({r['unit_id'] for r in results
                                                   if r.get('response', {}).get('followup', {}).get('observed_s', 0) > 0}),
            'statistical_inference': 'not_computed; repeated events within a unit are dependent',
            'limitations': ['Clock transformations are upstream inputs, not fitted here.',
                            'Unknown timing error is never converted into a measured physical delay.',
                            'Threshold onset resolution is an interval, and may be left/gap censored.',
                            'Missing path-layer measurements retain unsupported entries, not healthy-path conclusions.']}


if __name__ == '__main__':
    from investigation_io import run_analysis_cli
    run_analysis_cli(analyze, __file__, __doc__)
