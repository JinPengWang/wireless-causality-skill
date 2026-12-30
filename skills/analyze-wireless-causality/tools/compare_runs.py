"""Summarize compatible measurements and compare declared independent pairs."""
import argparse
import math
from collections import defaultdict
import numpy as np
from common import (finite_number, known_identity, measurement_signature, read_json,
                    same_time, source_paths, validate_windows, write_json, ensure_output_safe)


def _exact_prefix_sums(values):
    """Shewchuk-exact running prefix sums in O(N), matching math.fsum(values[:i+1])."""
    partials = []
    prefix = []
    for x in values:
        i = 0
        for y in partials:
            if abs(x) < abs(y):
                x, y = y, x
            hi = x + y
            lo = y - (hi - x)
            if lo:
                partials[i] = lo
                i += 1
            x = hi
        partials[i:] = [x]
        prefix.append(math.fsum(partials))
    return prefix


def weighted_quantile(values, weights, q):
    order = np.argsort(values)
    v = np.asarray(values)[order]
    w = np.asarray(weights)[order].tolist()
    prefix = _exact_prefix_sums(w)
    total = prefix[-1]
    # A jump at the requested probability is inclusive. Subtracting decimal
    # time endpoints can put its weight a few floating-point steps short.
    target = q * total - 4 * math.ulp(total)
    left, right = 0, len(w) - 1
    while left < right:
        mid = (left + right) // 2
        if prefix[mid] >= target:
            right = mid
        else:
            left = mid + 1
    return float(v[left])


def summarize(windows, min_coverage=0.8):
    min_coverage = finite_number(min_coverage, 'min_coverage', positive=True)
    if min_coverage > 1:
        raise ValueError('min_coverage must be in (0,1]')
    groups = defaultdict(list)
    for w in validate_windows(windows):
        groups[tuple(w[k] for k in ['run_id', 'entity', 'direction', 'condition', 'pair_id', 'metric', 'unit'])].append(w)
    result = []
    for key, rows in groups.items():
        rows.sort(key=lambda r: r['start_s'])
        valid = [r for r in rows if r['value'] is not None and r['coverage'] >= min_coverage]
        durations = [r['end_s'] - r['start_s'] for r in valid]
        coverage = [r['coverage'] for r in valid]
        weights = [duration * fraction for duration, fraction in zip(durations, coverage)]
        item = dict(zip(['run_id', 'entity', 'direction', 'condition', 'pair_id', 'metric', 'unit'], key))
        item.update(kind=rows[0].get('kind', 'external_interval_mean'), definition=rows[0]['definition'],
                    measurement_id=rows[0].get('measurement_id'),
                    measurement_signature=list(measurement_signature(rows[0])),
                    total_windows=len(rows), valid_windows=len(valid), excluded_windows=len(rows) - len(valid),
                    valid_seconds=math.fsum(weights),
                    analyzed_span_s=rows[-1]['end_s'] - rows[0]['start_s'],
                    represented_window_seconds=sum(r['end_s'] - r['start_s'] for r in rows))
        item['valid_time_fraction'] = item['valid_seconds'] / item['analyzed_span_s']
        if valid:
            values = [r['value'] for r in valid]
            # A nominally equal window grid can have different represented
            # widths after subtraction, especially with large time origins.
            # On that grid the common width cancels from all relative weights.
            uniform = all(same_time(duration, durations[0], max(abs(r['start_s']), abs(r['end_s'])))
                          for r, duration in zip(valid, durations))
            summary_weights = coverage if uniform else weights
            mean = float(np.average(values, weights=summary_weights))
            item['mean_aggregation'] = 'valid_duration_weighted'
            if item['kind'] in {'ratio', 'event_mean', 'event_fraction'}:
                if any(not {'aggregation_numerator', 'aggregation_denominator', 'scale'} <= r.keys() for r in valid):
                    raise ValueError('Count/observation means require retained primitives')
                scales = {r['scale'] for r in valid}
                if len(scales) != 1:
                    raise ValueError('Inconsistent metric scale')
                denominator = sum(r['aggregation_denominator'] for r in valid)
                mean = sum(r['aggregation_numerator'] for r in valid) / denominator * next(iter(scales))
                item['mean_aggregation'] = 'pooled_counts_or_observations'
            item.update(mean=finite_number(mean, 'run mean'), p10=weighted_quantile(values, summary_weights, .1),
                        median=weighted_quantile(values, summary_weights, .5), p90=weighted_quantile(values, summary_weights, .9))
            item['spread_p90_p10'] = item['p90'] - item['p10']
        else:
            item.update(mean=None, p10=None, median=None, p90=None, spread_p90_p10=None)
        result.append(item)
    return result


def paired_compare(summaries, reference, seed=0, bootstrap=1000, min_pairs=8):
    if any(type(x) is not int for x in [seed, bootstrap, min_pairs]) or seed < 0 or min_pairs < 2 or bootstrap < 100:
        raise ValueError('Invalid seed or inference budget')
    strata = defaultdict(dict)
    cohort_runs = defaultdict(list)
    excluded_runs = defaultdict(list)
    entities, contracts = set(), {}
    for s in summaries:
        entities.add(s['entity'])
        signature = measurement_signature(s)
        family = (s['direction'], s['metric'], s['unit'])
        if family in contracts and contracts[family] != signature:
            raise ValueError('Incompatible measurement contracts: harmonize definitions and weighting before comparison')
        contracts[family] = signature
        cohort_key = (family, s['entity'])
        cohort_runs[cohort_key].append(s)
        reasons = []
        if s['mean'] is None:
            reasons.append('no_valid_mean')
        else:
            finite_number(s['mean'], 'summary mean')
        reasons.extend('unknown_' + k for k in ['pair_id', 'condition', 'direction', 'entity']
                       if not known_identity(s[k]))
        if reasons:
            excluded_runs[cohort_key].append({'run_id': s['run_id'], 'condition': s['condition'],
                                              'pair_id': s['pair_id'], 'reasons': reasons})
            continue
        key = (s['direction'], s['condition'], s['pair_id'], s['metric'], s['unit'])
        if s['entity'] in strata[key]:
            raise ValueError('Multiple runs per entity/pair/condition: define independent units first')
        strata[key][s['entity']] = s
    if reference not in entities:
        raise ValueError('Reference entity absent')

    def coverage(family, entity, matched):
        key = (family, entity)
        registered = cohort_runs.get(key, [])
        excluded = excluded_runs.get(key, [])
        return {'registered_runs': len(registered), 'analyzable_runs': len(registered) - len(excluded),
                'matched_runs': matched, 'excluded_before_matching': excluded,
                'matched_fraction_of_registered_runs': matched / len(registered) if registered else None}

    output = []
    for family in sorted(contracts):
        direction, metric, unit = family
        for target in sorted(entities - {reference}):
            if (family, reference) not in cohort_runs and (family, target) not in cohort_runs:
                continue
            keys = sorted(k for k in strata if (k[0], k[3], k[4]) == family)
            refkeys = [k for k in keys if reference in strata[k]]
            targetkeys = [k for k in keys if target in strata[k]]
            common = [k for k in refkeys if target in strata[k]]
            pair_differences = defaultdict(list)
            condition_contrasts = []
            for k in common:
                ref, other = strata[k][reference], strata[k][target]
                delta = other['mean'] - ref['mean']
                pair_differences[k[2]].append(delta)
                condition_contrasts.append({'pair_id': k[2], 'condition': k[1], 'reference_run': ref['run_id'],
                                            'target_run': other['run_id'], 'target_minus_reference': delta,
                                            'reference_valid_time_fraction': ref.get('valid_time_fraction'),
                                            'target_valid_time_fraction': other.get('valid_time_fraction'),
                                            'incomplete_observation': any(x.get('valid_time_fraction', 0) < 1 - 1e-9 for x in [ref, other])})
            pairs = [{'pair_id': key, 'n_conditions': len(pair_differences[key]),
                      'target_minus_reference': float(np.mean(pair_differences[key]))} for key in sorted(pair_differences)]
            diffs = np.array([p['target_minus_reference'] for p in pairs])
            blocked = 'blocked_no_common_support' if refkeys or targetkeys else 'blocked_no_eligible_pairs'
            row = {'reference': reference, 'target': target, 'direction': direction, 'metric': metric, 'unit': unit,
                   'measurement_signature': list(contracts[(direction, metric, unit)]),
                   'n_pairs': len(diffs), 'common_conditions': len(common),
                   'condition_contrasts': condition_contrasts, 'pair_contrasts': pairs,
                   'reference_cohort': coverage(family, reference, len(common)),
                   'target_cohort': coverage(family, target, len(common)),
                   'support_fraction_basis': 'Matched runs divided by analyzable runs on each side; '
                                             'see each cohort for coverage of all submitted runs.',
                   'reference_support_fraction': len(common) / len(refkeys) if refkeys else 0,
                   'target_support_fraction': len(common) / len(targetkeys) if targetkeys else 0,
                   'unmatched_reference': [list(k) for k in refkeys if k not in common],
                   'unmatched_target': [list(k) for k in targetkeys if k not in common],
                   'mean_target_minus_reference': float(diffs.mean()) if len(diffs) else None,
                   'ci95': None, 'status': 'descriptive_paired' if len(diffs) else blocked}
            if len(diffs) >= min_pairs:
                if bootstrap * len(diffs) > 10000000:
                    raise ValueError('Bootstrap budget exceeds 10 million draws')
                rng = np.random.default_rng(seed)
                draws = np.mean(rng.choice(diffs, (bootstrap, len(diffs)), replace=True), axis=1)
                row['ci95'] = [float(x) for x in np.quantile(draws, [.025, .975])]
            row['assumptions'] = 'Equal weight per declared independent pair; conditions averaged within pair. CI assumes independence and is marginal, not simultaneous. Not a causal vendor effect.'
            output.append(row)
    return output or [{'status': 'blocked_no_eligible_pairs',
                       'reason': 'Provide verified pair identities, conditions, directions and at least two entities',
                       'cohorts': [{'direction': f[0], 'metric': f[1], 'unit': f[2], 'entity': entity,
                                    **coverage(f, entity, 0)} for f, entity in sorted(cohort_runs)]}]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--windows', required=True)
    p.add_argument('--output', required=True)
    p.add_argument('--reference')
    p.add_argument('--min-coverage', type=float, default=.8)
    p.add_argument('--seed', type=int, default=0)
    a = p.parse_args()
    q = read_json(a.windows)
    inputs = [a.windows] + source_paths(q)
    ensure_output_safe(a.output, inputs, '.json')
    summaries = summarize(q['windows'], a.min_coverage)
    write_json(a.output, {'summaries': summaries,
                         'comparisons': paired_compare(summaries, a.reference, a.seed) if a.reference else [],
                         'min_coverage': a.min_coverage, 'seed': a.seed}, inputs)


if __name__ == '__main__':
    main()
