"""Find comparable observed state sequences around outcome crossings in periodic tables."""
import argparse
import math
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from common import (finite_number, known_identity, number, require_keys, sha256,
                    source_paths, write_json)
from field_semantics import SourceSelection, filter_type, strings, text
from investigation_io import provenance, snapshot_json


def _cell(value, column):
    if value is None or isinstance(value, str) and not value.strip():
        return None
    if type(value) not in (str, int, float, bool) or isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f'Adapt non-scalar or nonfinite values in {column}')
    return value


def _key(values):
    return tuple((filter_type(v), v) for v in values)


def _pattern(values):
    if None in values:
        return 'state_missing'
    a, b, c = _key(values)
    if a == b:
        return 'held' if b == c else 'changed_by_followup'
    return 'changed_by_onset' if b == c else 'reverted' if a == c else 'changed_twice'


def _finish(event, after=None, reason=None):
    event['followup'] = after
    event['outcome'] = ('unobserved' if after is None else
                        'still_adverse' if after['adverse'] else 'back_in_range')
    event['followup_limit'] = reason
    event['patterns'] = {}
    for column in event['onset']['states']:
        if after is None:
            pattern = 'no_followup'
        else:
            steps = (event['prior'], event['onset'], after)
            if any(column in step['unresolved_states'] for step in steps):
                pattern = 'state_unresolved'
            else:
                pattern = _pattern([step['states'][column] for step in steps])
        event['patterns'][column] = pattern


def _summaries(events, controls):
    summaries = []
    for control in controls:
        groups = defaultdict(list)
        for i, event in enumerate(events):
            patterns = event['patterns']
            others = [v for k, v in patterns.items() if k != control]
            context = ('no_followup' if event['followup'] is None else
                       'no_other_measured' if not others else
                       'other_change' if any(v not in ('held', 'state_missing', 'state_unresolved') for v in others) else
                       'other_unknown' if any(v != 'held' for v in others) else 'others_held')
            group = _key(event['conditions'].values())
            groups[group, patterns[control], context, event['outcome']].append(i)
        summaries.append({'control': control, 'cells': [
            {'conditions': events[indices[0]]['conditions'], 'pattern': pattern,
             'other_states': other, 'outcome': outcome, 'n_onsets': len(indices),
             'event_indices': indices}
            for (_, pattern, other, outcome), indices in sorted(groups.items())]})
    return summaries


def _comparisons(events):
    """Only compare holds with a single observed change from the same starting state."""
    groups = {}
    for i, event in enumerate(events):
        if not event['followup']:
            continue
        patterns = event['patterns']
        if any(p not in ('held', 'changed_by_followup') for p in patterns.values()):
            continue
        changes = [k for k, p in patterns.items() if p == 'changed_by_followup']
        if len(changes) > 1:
            continue
        states = event['onset']['states']
        key = tuple(_key(v.values()) for v in (event['series'], event['conditions'], states))
        held, alternatives = groups.setdefault(key, (defaultdict(list), {}))
        if not changes:
            held[event['outcome']].append(i)
        else:
            control = changes[0]
            target = event['followup']['states'][control]
            target_key = (control, filter_type(target), target)
            alternatives.setdefault(target_key, defaultdict(list))[event['outcome']].append(i)
    # Store shared holds once even when a group has many alternative targets.
    return [{'held': dict(held), 'changes': [
        {'control': c, 'target': t, 'outcomes': dict(counts)}
        for (c, _, t), counts in alternatives.items()]}
        for held, alternatives in groups.values() if held and alternatives]


def _sustained_recovery_start(steps, recovery_hold_steps):
    run = 0
    for idx, step in enumerate(steps):
        if not step['adverse']:
            run += 1
            if run >= recovery_hold_steps:
                return steps[idx - recovery_hold_steps + 1]['step']
        else:
            run = 0
    return None


def _finalize_window(event, collected, followup_steps, recovery_hold_steps, truncated_reason):
    steps = [step for step, _ in collected]
    first_recovery_step = next((s['step'] for s in steps if not s['adverse']), None)
    sustained_start = _sustained_recovery_start(steps, recovery_hold_steps)
    onset_states = event['onset']['states']
    onset_unresolved = set(event['onset']['unresolved_states'])
    first_control_change = {}
    for control, onset_val in onset_states.items():
        if onset_val is None or control in onset_unresolved:
            continue
        onset_key = (filter_type(onset_val), onset_val)
        for step, step_unresolved in collected:
            val = step['states'][control]
            if val is None or control in step_unresolved:
                continue
            if (filter_type(val), val) != onset_key:
                first_control_change[control] = {
                    'step': step['step'],
                    'from_state': onset_val,
                    'to_state': val,
                }
                break
    event['followup_window'] = {
        'requested_steps': followup_steps,
        'observed_steps': len(steps),
        'truncated_reason': truncated_reason,
        'window_censored': len(steps) < followup_steps,
        'steps': steps,
        'first_recovery_step': first_recovery_step,
        'sustained_recovery': sustained_start is not None,
        'first_control_change': first_control_change,
    }
    return [set(step_unresolved) for _, step_unresolved in collected]


def _horizon_summary(events, controls, followup_steps, recovery_hold_steps, window_unresolved):
    step_counts = Counter()
    per_control = {c: {'changed_within_horizon': 0, 'held_within_horizon': 0,
                       'recovered_after_change': 0, 'recovered_while_held': 0}
                   for c in controls}
    n_complete = n_censored = n_any = n_sustained = 0
    for event_idx, event in enumerate(events):
        fw = event['followup_window']
        if fw['window_censored']:
            n_censored += 1
        else:
            n_complete += 1
        if fw['first_recovery_step'] is not None:
            n_any += 1
            step_counts[fw['first_recovery_step']] += 1
        if fw['sustained_recovery']:
            n_sustained += 1
        sustained_start = _sustained_recovery_start(fw['steps'], recovery_hold_steps)
        onset_states = event['onset']['states']
        onset_unresolved = set(event['onset']['unresolved_states'])
        step_unresolved_list = window_unresolved[event_idx]
        for c in controls:
            if c in fw['first_control_change']:
                per_control[c]['changed_within_horizon'] += 1
                change_step = fw['first_control_change'][c]['step']
                if sustained_start is not None and sustained_start >= change_step:
                    per_control[c]['recovered_after_change'] += 1
            elif fw['observed_steps'] > 0:
                onset_val = onset_states[c]
                if onset_val is not None and c not in onset_unresolved:
                    onset_key = (filter_type(onset_val), onset_val)
                    all_held = all(
                        step['states'][c] is not None
                        and c not in step_unresolved_list[i]
                        and (filter_type(step['states'][c]), step['states'][c]) == onset_key
                        for i, step in enumerate(fw['steps'])
                    )
                    if all_held:
                        per_control[c]['held_within_horizon'] += 1
                        if fw['sustained_recovery']:
                            per_control[c]['recovered_while_held'] += 1
    return {
        'followup_steps': followup_steps,
        'recovery_hold_steps': recovery_hold_steps,
        'n_onsets': len(events),
        'n_complete_windows': n_complete,
        'n_censored_windows': n_censored,
        'n_any_recovery': n_any,
        'n_sustained_recovery': n_sustained,
        'recovery_step_counts': {str(step): count for step, count in sorted(step_counts.items())},
        'controls': per_control,
    }


def analyze(request, base=None):
    required = {'schema_version', 'source', 'time', 'series_columns', 'controls', 'outcome'}
    require_keys(request, required, required | {'condition_columns', 'followup_steps', 'recovery_hold_steps'}, 'state contrast request')
    if type(request['schema_version']) is not int or request['schema_version'] != 1:
        raise ValueError('Expected schema_version 1')
    followup_steps = request.get('followup_steps', 1)
    if type(followup_steps) is not int or followup_steps < 1:
        raise ValueError('followup_steps must be a positive integer >= 1')
    recovery_hold_steps = request.get('recovery_hold_steps', 1)
    if type(recovery_hold_steps) is not int or recovery_hold_steps < 1:
        raise ValueError('recovery_hold_steps must be a positive integer >= 1')
    if recovery_hold_steps > followup_steps:
        raise ValueError('recovery_hold_steps must be <= followup_steps')
    source = request['source']
    require_keys(source, {'path'}, {'path', 'header_row', 'sheet', 'field_profile', 'encoding'}, 'source')
    if 'encoding' in source:
        text(source['encoding'], 'source encoding')
    base = Path.cwd() if base is None else Path(base)
    path = (base / text(source['path'], 'table path')).resolve()
    source = dict(source, path=str(path))
    if 'field_profile' in source:
        spec = source['field_profile']
        require_keys(spec, {'path', 'sha256'}, {'path', 'sha256'}, 'field_profile')
        source['field_profile'] = dict(spec, path=str((base / text(spec['path'], 'profile path')).resolve()))
    selection = SourceSelection(source)
    timing, outcome = request['time'], request['outcome']
    keys = {'column', 'scale', 'max_gap_s'}
    require_keys(timing, keys, keys, 'time')
    scale = Decimal(str(finite_number(timing['scale'], 'time scale', positive=True)))
    gap = Decimal(str(finite_number(timing['max_gap_s'], 'maximum gap', positive=True)))
    keys = {'column', 'unit', 'definition', 'threshold', 'bad_direction', 'basis'}
    require_keys(outcome, keys, keys | {'exposure_column'}, 'outcome')
    for key in ('definition', 'unit', 'basis'):
        text(outcome[key], key)
    if outcome['bad_direction'] not in ('above', 'below'):
        raise ValueError('Use above or below for bad_direction')
    above = outcome['bad_direction'] == 'above'
    threshold = finite_number(outcome['threshold'], 'threshold')
    series = strings(request['series_columns'], 'series_columns', True)
    conditions = strings(request.get('condition_columns', []), 'condition_columns')
    controls = strings(request['controls'], 'controls', True)
    names = [text(timing['column'], 'time column'), text(outcome['column'], 'outcome column')]
    if 'exposure_column' in outcome:
        names.append(text(outcome['exposure_column'], 'exposure column'))
    names += series + conditions + controls
    if len(names) != len(set(names)):
        raise ValueError('Use distinct time, series, condition, outcome, exposure and control columns')

    before = sha256(path)
    tracks, events, excluded = {}, [], Counter()
    window_unresolved = {}
    last_times, series_seen = {}, set()
    pairs = left_adverse = 0
    for rowno, row in selection.rows(names):
        entity = [_cell(row[name], name) for name in series]
        if any(v is None or isinstance(v, str) and not known_identity(v) for v in entity):
            raise ValueError(f'Unknown series identity at row {rowno}. Resolve segmentation before comparison.')
        key = _key(entity)
        series_seen.add(key)
        previous, pending, open_windows = tracks.pop(key, (None, None, []))
        group = [_cell(row[name], name) for name in conditions]
        raw_time = row[timing['column']]
        instant = None if number(raw_time) is None else Decimal(str(raw_time)) * scale
        if instant is not None:
            if key in last_times and instant <= last_times[key]:
                raise ValueError(f'Non-increasing time in one series at row {rowno}. Split resets and resolve ties.')
            last_times[key] = instant
        y = number(row[outcome['column']])
        exposure = number(row[outcome['exposure_column']]) if 'exposure_column' in outcome else 1
        reason = ('missing_time' if instant is None else
                  'missing_condition' if any(v is None or isinstance(v, str) and not known_identity(v) for v in group) else
                  'invalid_outcome' if y is None else
                  'invalid_exposure' if exposure is None or exposure <= 0 else None)
        if reason:
            excluded[reason] += 1
            if pending is not None:
                _finish(pending, reason=reason)
            for event_idx, evt, _, collected in open_windows:
                window_unresolved[event_idx] = _finalize_window(evt, collected, followup_steps, recovery_hold_steps, reason)
            continue
        states = {c: _cell(row[c], c) for c in controls}
        ambiguous = [c for c, v in states.items() if c not in selection.bindings
                     and isinstance(v, str) and not known_identity(v)]
        observation = {'row': rowno, 'time_s': finite_number(instant, 'scaled time'),
                       'value': y, 'adverse': y > threshold if above else y < threshold,
                       'states': states, 'unresolved_states': ambiguous}
        if Decimal(str(observation['time_s'])) != instant:
            observation['decimal_time_s'] = str(instant)
        if previous:
            old_time, old_group, prior = previous
            reason = ('condition_change' if old_group != _key(group) else
                      'time_gap' if instant - old_time > gap else None)
            if reason:
                excluded[reason] += 1
                if pending is not None:
                    _finish(pending, reason=reason)
                for event_idx, evt, _, collected in open_windows:
                    window_unresolved[event_idx] = _finalize_window(evt, collected, followup_steps, recovery_hold_steps, reason)
                open_windows = []
                previous = None
        pending_next = None
        next_open_windows = []
        if previous:
            pairs += 1
            if pending is not None:
                _finish(pending, observation)
            for event_idx, evt, onset_instant, collected in open_windows:
                step_entry = {
                    'step': len(collected) + 1,
                    'row': observation['row'],
                    'time_s': observation['time_s'],
                    'elapsed_from_onset_s': finite_number(instant - onset_instant, 'elapsed_from_onset_s'),
                    'value': observation['value'],
                    'adverse': observation['adverse'],
                    'states': observation['states'],
                }
                collected.append((step_entry, ambiguous))
                if len(collected) == followup_steps:
                    window_unresolved[event_idx] = _finalize_window(evt, collected, followup_steps, recovery_hold_steps, None)
                else:
                    next_open_windows.append((event_idx, evt, onset_instant, collected))
            if not prior['adverse'] and observation['adverse']:
                event_idx = len(events)
                pending_next = {'series': dict(zip(series, entity)), 'conditions': dict(zip(conditions, group)),
                                'prior': prior, 'onset': observation}
                events.append(pending_next)
                if followup_steps > 1:
                    next_open_windows.append((event_idx, pending_next, instant, []))
        elif observation['adverse']:
            left_adverse += 1
        tracks[key] = ((instant, _key(group), observation), pending_next, next_open_windows)
    for _, pending, open_windows in tracks.values():
        if pending is not None:
            _finish(pending, reason='end_of_series')
        for event_idx, evt, _, collected in open_windows:
            window_unresolved[event_idx] = _finalize_window(evt, collected, followup_steps, recovery_hold_steps, 'end_of_series')
    if before != sha256(path):
        raise ValueError('Table changed during analysis')
    result = {'schema_version': 1, 'configuration': request,
              'source': {'path': str(path), 'sha256': before, 'scanned_rows': selection.scanned,
                         **selection.provenance},
              'n_series': len(series_seen), 'n_adjacent_pairs': pairs, 'breaks': dict(excluded),
              'n_left_censored_adverse': left_adverse, 'n_onsets': len(events),
              'n_followed': sum(event['followup'] is not None for event in events),
              'state_contrasts': _summaries(events, controls), 'onsets': events,
              'same_state_comparisons': _comparisons(events),
              'scope': 'Observed readings at threshold crossings and the next eligible report. '
                       'Rows can overlap. No trigger, physical actuation, sustained recovery or causal effect is inferred.'}
    if followup_steps > 1:
        result['horizon_summary'] = _horizon_summary(events, controls, followup_steps, recovery_hold_steps, window_unresolved)
        result['scope'] = ('Observed readings at threshold crossings and up to the configured multi-step follow-up horizon. '
                           'Rows and follow-up windows can overlap. No trigger, physical actuation or causal effect is inferred.')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    path = Path(args.request).resolve()
    request, digest = snapshot_json(path)
    result = analyze(request, path.parent)
    sources = [Path(p) for p in source_paths(result)]
    result['provenance'] = provenance(path, sources, [
        Path(__file__), *(Path(__file__).with_name(f) for f in ('common.py', 'field_semantics.py', 'investigation_io.py'))])
    src = result['source']
    profile = src.get('field_profile')
    artifacts = [src] + ([profile, *profile['reference_artifacts']] if profile else [])
    if sha256(path) != digest or any(sha256(a['path']) != a['sha256'] for a in artifacts):
        raise ValueError('Input changed during analysis')
    write_json(args.output, result, [path, *sources])


if __name__ == '__main__':
    main()
