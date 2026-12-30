"""Bound timing of reviewed control episodes without inferring triggers or treatment effects."""
from decimal import Decimal
from itertools import combinations
from pathlib import Path

from common import finite_number, known_identity, require_keys
from control_diagnosis import review
from investigation_io import run_analysis_cli


# Durations are physical differences only after the adapter has established the clock.
STAGES = ('eligible', 'decision', 'effective')
PHASES = {
    'decision': ('eligible', 'decision'),
    'actuation': ('decision', 'effective'),
    'response': ('eligible', 'effective'),
}
CONTEXT = {
    'onset_to_input': ('degradation', 'input_available'),
    'input_to_eligibility': ('input_available', 'eligible'),
    'onset_to_eligibility': ('degradation', 'eligible'),
    'onset_to_effective': ('degradation', 'effective'),
    'effective_to_recovery': ('effective', 'recovery'),
    'effective_to_report': ('effective', 'reported'),
    'action_slack': ('effective', 'deadline'),
    'recovery_slack': ('recovery', 'deadline'),
}
MARKS = set(STAGES).union(*CONTEXT.values())


def _text(value, label):
    if not known_identity(value) or value.strip().startswith(('REPLACE_', 'TODO', 'TBD')):
        raise ValueError('Supply a resolved ' + label)
    return value


def _seconds(value):
    if type(value) not in (int, float):
        raise ValueError('Times and budgets must be numeric seconds')
    finite_number(value, 'Time in seconds')
    return Decimal(str(value))


def _mark(spec):
    fields = {'clock_id', 'bounds_s', 'evidence'}
    require_keys(spec, fields, fields, 'Timing mark')
    _text(spec['evidence'], 'evidence location')
    bounds = spec['bounds_s']
    if not isinstance(bounds, list) or len(bounds) != 2:
        raise ValueError('bounds_s needs two endpoints')
    lo, hi = map(_seconds, bounds)
    if lo > hi:
        raise ValueError('Reversed time bounds')
    return _text(spec['clock_id'], 'clock_id'), lo, hi


def _difference(start, end):
    if start is None or end is None:
        return {'status': 'missing_mark'}
    if start[0] != end[0]:
        return {'status': 'different_clocks'}
    low, high = end[1] - start[2], end[2] - start[1]
    order = ('before' if high < 0 else 'after' if low > 0 else
             'coincident' if low == high == 0 else 'unresolved')
    return {'status': 'bounded', 'end_relative_to_start': order, 'bounds_s': [low, high]}


def _output(result):
    """Compare before rounding. Keep decimal text when JSON output loses precision."""
    if 'bounds_s' in result:
        exact = result['bounds_s']
        result['bounds_s'] = [finite_number(x, 'Elapsed time') for x in exact]
        if any(_seconds(v) != x for v, x in zip(result['bounds_s'], exact)):
            result['decimal_bounds_s'] = list(map(str, exact))
    if 'observed_for_at_least_s' in result:
        duration = result['observed_for_at_least_s']
        result['observed_for_at_least_s'] = finite_number(duration, 'Follow-up')
        if _seconds(result['observed_for_at_least_s']) != duration:
            result['decimal_observed_for_at_least_s'] = str(duration)
    return result


def _budget(result, spec, conflict):
    keys = {'limit_s', 'basis'}
    require_keys(spec, keys, keys, 'Policy budget')
    _text(spec['basis'], 'policy basis')
    limit = _seconds(spec['limit_s'])
    if limit < 0:
        raise ValueError('Negative policy budget')
    if conflict:
        return 'inconsistent_sequence'
    if result['status'] == 'right_censored':
        # No matching action through the inclusive endpoint. It may never occur.
        return 'exceeded' if result['observed_for_at_least_s'] >= limit else 'unresolved'
    if result['status'] != 'bounded':
        return result['status']
    lo, hi = result['bounds_s']
    if lo < 0:
        return 'order_unresolved'
    return 'exceeded' if lo > limit else 'within' if hi <= limit else 'unresolved'


def _episode(row):
    required = {'episode_id', 'unit_id', 'control', 'marks'}
    require_keys(row, required, required | {'budgets', 'unseen_through'}, 'Episode')
    for key in ('episode_id', 'unit_id', 'control'):
        _text(row[key], key)
    require_keys(row['marks'], set(), MARKS, 'marks')
    if not row['marks']:
        raise ValueError('Supply at least one observed mark')
    marks = {k: _mark(v) for k, v in row['marks'].items()}
    budgets = row.get('budgets', {})
    require_keys(budgets, set(), PHASES, 'budgets')
    unseen = row.get('unseen_through', {})
    require_keys(unseen, set(), {'decision', 'effective'}, 'unseen_through')
    if marks.keys() & unseen.keys():
        raise ValueError('Stage is both observed and unseen')
    if ('decision' in unseen and 'eligible' not in marks) or (
            'effective' in unseen and not {'eligible', 'decision'} & marks.keys()):
        raise ValueError('Censored follow-up needs its observed starting stage')
    ends = {k: _mark(v) for k, v in unseen.items()}

    conflicts = []
    for a, b in combinations(STAGES, 2):
        if _difference(marks.get(a), marks.get(b)).get('end_relative_to_start') == 'before':
            conflicts.append(f'{b} precedes {a}')
    if 'decision' in ends and 'effective' in marks:
        end, applied = ends['decision'], marks['effective']
        # Follow-up is inclusive even when the two timing intervals just touch.
        if end[0] == applied[0] and applied[2] <= end[1]:
            conflicts.append('effective during confirmed absence of decision')
    phases = {}
    for name, (a, b) in PHASES.items():
        if b in ends and a in marks:
            if marks[a][0] != ends[b][0]:
                result = {'status': 'different_clocks'}
            else:
                duration = ends[b][1] - marks[a][2]
                result = ({'status': 'right_censored', 'observed_for_at_least_s': duration}
                          if duration >= 0 else {'status': 'followup_unresolved'})
        else:
            result = _difference(marks.get(a), marks.get(b))
        if name in budgets:
            result['budget_status'] = _budget(result, budgets[name], conflicts)
        phases[name] = _output(result)
    context = {name: _output(_difference(marks.get(a), marks.get(b))) for name, (a, b) in CONTEXT.items()}
    return {**row, 'sequence_conflicts': conflicts, 'phases': phases, 'context': context}


def analyze(request, data):
    require_keys(request, {'schema_version', 'data'}, {'schema_version', 'data'}, 'Request')
    require_keys(data, {'schema_version', 'episodes'}, {'schema_version', 'episodes', 'sources'}, 'Data')
    for obj in (request, data):
        if type(obj['schema_version']) is not int or obj['schema_version'] != 1:
            raise ValueError('Expected schema_version 1')
    if not isinstance(data['episodes'], list) or not data['episodes']:
        raise ValueError('Supply a nonempty episodes array')
    rows = [_episode(row) for row in data['episodes']]
    keys = {(r['unit_id'], r['episode_id'], r['control']) for r in rows}
    if len(keys) != len(rows):
        raise ValueError('Duplicate unit, episode and control')
    return {'schema_version': 1, 'configuration': request, 'control_responses': rows,
            'review': review(rows),
            'n_declared_units': len({r['unit_id'] for r in rows}),
            'n_episodes': len({(r['unit_id'], r['episode_id']) for r in rows}),
            'limitations': ['Conditional on supplied stage identities, timing bounds and coverage.',
                            'Repeated actions can be dependent. Timing alone cannot validate a mechanism.']}


if __name__ == '__main__':
    run_analysis_cli(analyze, __file__, __doc__, [Path(__file__).with_name('control_diagnosis.py')])
