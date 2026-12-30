"""Screen verified control timings for specific explanations and contrary cases."""
from collections import Counter, defaultdict
from decimal import Decimal

from common import finite_number


# Each cue is a falsifiable observation or a missing measurement, never a cause label.
GUIDE = {
    'sequence_conflict': 'Verify clock alignment, action identity and cancellations before judging timing.',
    'recovered_before_application': 'Recovery preceded application. Check spontaneous recovery, another action or a pairing error.',
    'late_at_eligibility': 'The deadline had passed by eligibility. Check observation freshness, holds and an earlier feasible trigger.',
    'crossed_during_decision': 'Eligibility was in time and the order was late. Check decision scheduling, including time remaining at eligibility.',
    'crossed_during_actuation': 'The order was in time and application was late. Separate execution delay from a short remaining service budget.',
    'application_late_stage_open': 'Application missed the deadline. Locate eligibility and order times before assigning delay to either stage.',
    'recovery_late_after_timely_application': 'Check service gain, remaining backlog and downstream delivery after the timely action.',
    'decision_over_limit': 'Check controller processing and queueing against the cited decision limit.',
    'actuation_over_limit': 'Check deferral, delivery of the command and application at its target.',
    'response_over_limit': 'Compare component timings against the total response budget. Avoid counting the same delay twice.',
    'no_application_by_deadline': 'Continuous follow-up rules out application by this deadline. Check permission, deferral or cancellation.',
    'no_decision_by_deadline': 'Continuous follow-up rules out a matching order by this deadline. Check why eligibility did not lead to an order.',
    'application_timely': 'Late application is weakly supported for this deadline. Check the size and target of the action.',
    'recovery_timely': 'The recorded recovery met the deadline. Retain this case when reviewing failures.',
    'application_unobserved': 'Locate applied state or a bounded acknowledgement. An order or report alone leaves execution open.',
    'recovery_unobserved': 'Measure the user outcome before assigning a service failure or benefit.',
    'input_unobserved': 'Do not assign the full onset-to-eligibility interval to sensing. Locate controller input availability.',
    'eligibility_unobserved': 'Check what the controller could see, whether an alternative was permitted and when the rule was satisfied.',
    'other_controls_present': 'Inspect the other controls in this episode and compare episodes where they differed.',
    'timing_unresolved': 'Review the deadline basis, measurement resolution, clock relation or absent stages.',
}


def _slack(mark, deadline):
    if mark is None or deadline is None:
        return {'status': 'missing_mark'}
    if mark['clock_id'] != deadline['clock_id']:
        return {'status': 'different_clocks'}
    a, b = (Decimal(str(x)) for x in mark['bounds_s'])
    d, e = (Decimal(str(x)) for x in deadline['bounds_s'])
    low, high = d - b, e - a
    status = 'late' if high < 0 else 'in_time' if low >= 0 else 'unresolved'
    return {'status': status, 'bounds_s': [finite_number(t, 'Slack') for t in (low, high)]}


def _case(row, peers, index):
    marks = row['marks']
    slack = {key: _slack(marks.get(key), marks.get('deadline'))
             for key in ('eligible', 'decision', 'effective', 'recovery')}
    policy = {key: result.get('budget_status', 'no_limit') for key, result in row['phases'].items()}
    def at(stage):
        return slack[stage]['status']

    case = {'source_pointer': f'/control_responses/{index}', 'other_controls': peers,
            'slack_s': slack, 'policy': policy, 'cues': []}
    cues = case['cues']
    if row['sequence_conflicts']:
        cues.append('sequence_conflict')
        return case

    # The business deadline and the controller's own time limits answer different questions.
    if row['context']['effective_to_recovery'].get('end_relative_to_start') == 'before':
        cues.append('recovered_before_application')
    if at('eligible') == 'late':
        cues.append('late_at_eligibility')
    elif at('eligible') == 'in_time' and at('decision') == 'late':
        cues.append('crossed_during_decision')
    elif at('effective') == 'late':
        cues.append('crossed_during_actuation' if at('decision') == 'in_time' else 'application_late_stage_open')
    elif at('effective') == 'in_time' and at('recovery') == 'late':
        cues.append('recovery_late_after_timely_application')
    if at('effective') == 'in_time':
        cues.append('application_timely')
    if at('recovery') == 'in_time':
        cues.append('recovery_timely')
    for stage, end in row.get('unseen_through', {}).items():
        first = ('eligible',) if stage == 'decision' else ('eligible', 'decision')
        if any(at(k) == 'in_time' for k in first) and _slack(marks.get('deadline'), end)['status'] == 'in_time':
            cues.append('no_decision_by_deadline' if stage == 'decision' else 'no_application_by_deadline')
    cues.extend(k + '_over_limit' for k, status in policy.items() if status == 'exceeded')
    if 'effective' not in marks:
        cues.append('application_unobserved')
    if 'recovery' not in marks:
        cues.append('recovery_unobserved')
    if 'eligible' not in marks:
        cues.append('eligibility_unobserved')
    elif 'degradation' in marks and 'input_available' not in marks:
        cues.append('input_unobserved')
    if peers:
        cues.append('other_controls_present')
    if any(at(k) not in ('late', 'in_time') for k in ('effective', 'recovery')):
        cues.append('timing_unresolved')
    return case


def review(rows):
    """Group descriptive evidence without treating multiple actions as independent replications."""
    peers, groups = defaultdict(list), defaultdict(list)
    for index, row in enumerate(rows):
        peers[row['unit_id'], row['episode_id']].append(row['control'])
        groups[row['control']].append(index)
    cases = []
    for index, row in enumerate(rows):
        others = [p for p in peers[row['unit_id'], row['episode_id']] if p != row['control']]
        cases.append(_case(row, others, index))
    summaries, used = [], set()
    for control, indices in groups.items():
        counts, pairs = defaultdict(list), Counter()
        for i in indices:
            case = cases[i]
            for cue in case['cues']:
                counts[cue].append(i)
                used.add(cue)
            if 'sequence_conflict' not in case['cues']:
                pairs[case['slack_s']['effective']['status'], case['slack_s']['recovery']['status']] += 1
        summaries.append({
            'control': control, 'n_records': len(indices),
            'n_units': len({rows[i]['unit_id'] for i in indices}),
            'deadline_pairs': [{'application': a, 'recovery': b, 'count': n} for (a, b), n in sorted(pairs.items())],
            'cue_support': {cue: {'n_records': len(ids), 'n_units': len({rows[i]['unit_id'] for i in ids}),
                                  'response_indices': ids} for cue, ids in counts.items()}})
    return {'cases': cases, 'by_control': summaries, 'guide': {k: GUIDE[k] for k in sorted(used)},
            'scope': 'Cues overlap. Deadline pairs exclude conflicts. Compare like conditions and policies before judging causes.'}
