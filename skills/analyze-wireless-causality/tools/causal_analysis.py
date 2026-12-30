"""Configured association, predictive and paired-design investigations, with failures retained."""
import math
import re
from collections import Counter, defaultdict
from typing import NamedTuple
from common import finite_number, known_identity, require_keys


class Unsupported(ValueError):
    """Data or design does not support this particular backend."""


def text(value, label):
    if not isinstance(value, str) or not value.strip() or value.startswith(('REPLACE_', 'TODO')):
        raise ValueError('Provide ' + label)
    return value


def integer(value, label, minimum=1):
    if type(value) is not int or value < minimum:
        raise ValueError(label + ' must be an integer >= ' + str(minimum))
    return value


def load_rows(data):
    if type(data.get('schema_version')) is not int or data.get('schema_version') != 1 or not isinstance(data.get('records'), list) or not data['records']:
        raise ValueError('Provide schema_version=1 and nonempty normalized records')
    records, seen, units = [], set(), {}
    for index, original in enumerate(data['records']):
        row = dict(original)
        if not known_identity(row.get('recording_id')):
            raise ValueError('Declare the recording identity')
        if not known_identity(row.get('unit_id')):
            row['unit_id'] = None
        if not isinstance(row.get('values'), dict):
            raise ValueError('Each record needs a values mapping')
        row['values'] = dict(row['values'])
        row['time_s'] = finite_number(row.get('time_s'), 'record time_s')
        identity = (row['recording_id'], row['time_s'])
        if identity in seen:
            raise ValueError('Duplicate recording timestamp; reconcile in the adapter')
        seen.add(identity)
        if units.setdefault(row['recording_id'], row['unit_id']) != row['unit_id']:
            raise ValueError('A recording cannot change independent unit')
        row['_row_index'] = index
        records.append(row)
    return sorted(records, key=lambda r: (r['recording_id'], r['time_s']))


def prepare(request, task, rows):
    variables = request['variables']
    selected = [task['outcome'], task['exposure']] + task['controls']
    if len(set(selected)) != len(selected):
        raise ValueError('Outcome, exposure and control names must be distinct')
    for name in selected:
        if name not in variables:
            raise ValueError('Undeclared variable: ' + name)
        spec = variables[name]
        for key in ['meaning', 'unit', 'time_scale', 'role']:
            text(spec.get(key), name + '.' + key)
        if not isinstance(spec.get('derived_from', []), list):
            raise ValueError('derived_from must be a list')
    def ancestors(name, trail=()):
        if name in trail:
            raise ValueError('Cyclic variable derivation')
        result = set()
        for parent in variables[name].get('derived_from', []):
            if parent not in variables:
                raise ValueError('Undeclared derivation parent: ' + parent)
            result.add(parent)
            result |= ancestors(parent, trail + (name,))
        return result
    for name in selected:
        if ancestors(name) & (set(selected) - {name}):
            raise Unsupported('Selected variables have a declared deterministic derivation; do not infer a new causal relation')
    reasons = task.get('control_rationale', {})
    for control in task['controls']:
        text(reasons.get(control), 'control rationale for ' + control)
        if variables[control]['role'] in {'mediator', 'collider', 'post_treatment', 'outcome'}:
            raise Unsupported('Bundled adjustment does not support control role: ' + variables[control]['role'])
    for key in ['question', 'scope', 'independent_unit_definition', 'observation_weighting']:
        text(request.get(key), key)
    if request['observation_weighting'] != 'equal_rows_within_recording':
        raise Unsupported('These backends require reviewed equal-row weighting; adapt other estimands explicitly')
    if not isinstance(task.get('assumptions'), list) or not task['assumptions']:
        raise ValueError('State applicable model/design assumptions')
    for assumption in task['assumptions']:
        text(assumption, 'assumption')
    allow_discrete_controls = 'binary_outcome_association' in (task['method'], task.get('fallback'))
    control_set = set(task['controls'])
    for row in rows:
        for name in selected:
            value = row['values'].get(name)
            if value is not None:
                if allow_discrete_controls and name in control_set:
                    if isinstance(value, str):
                        if not value.strip():
                            raise ValueError('value ' + name + ' must be a nonempty string or finite scalar')
                    elif isinstance(value, bool):
                        pass
                    else:
                        row['values'][name] = finite_number(value, 'value ' + name)
                else:
                    row['values'][name] = finite_number(value, 'value ' + name)
    return selected


def grouped(rows):
    result = defaultdict(list)
    for row in rows:
        result[row['recording_id']].append(row)
    return result


def fit(features, outcome):
    import numpy as np
    x = np.column_stack([np.ones(len(features)), np.asarray(features, dtype=float)])
    y = np.asarray(outcome, dtype=float)
    if len(y) <= x.shape[1]:
        raise Unsupported('Too few complete observations for the specified design matrix')
    beta, _, rank, singular = np.linalg.lstsq(x, y, rcond=None)
    if rank != x.shape[1]:
        raise Unsupported('Rank-deficient model; no separate coefficient is estimable')
    residual = y - x @ beta
    if not np.isfinite(beta).all() or not np.isfinite(residual).all():
        raise ValueError('Non-finite fitted result')
    diagnostics = {'n': len(y), 'parameters': x.shape[1], 'rank': int(rank),
                   'condition_number': float(singular[0] / singular[-1]),
                   'residual_rmse': float(np.max(np.abs(residual))*np.sqrt(np.mean((residual/np.max(np.abs(residual)))**2))) if np.any(residual) else 0.,
                   'residual_lag1_correlation': None}
    normalized = residual / np.max(np.abs(residual)) if np.any(residual) else residual
    if len(normalized) > 2 and np.std(normalized[:-1]) > 0 and np.std(normalized[1:]) > 0:
        diagnostics['residual_lag1_correlation'] = float(np.corrcoef(normalized[:-1], normalized[1:])[0, 1])
    for key, value in diagnostics.items():
        if value is not None:
            finite_number(value, 'model diagnostic ' + key)
    return beta, diagnostics


def summarize_units(items, value_key):
    import numpy as np
    by_unit = defaultdict(list)
    for item in items:
        if item.get('status') == 'executed' and known_identity(item.get('unit_id')):
            by_unit[item['unit_id']].append(item[value_key])
    values = [{'unit_id': unit, 'value': float(np.mean(v)), 'recordings': len(v)} for unit, v in sorted(by_unit.items())]
    estimates = [x['value'] for x in values]
    mean = float(np.mean(estimates)) if estimates else None
    influence = [{'omitted_unit': row['unit_id'], 'estimate': float(np.mean([v['value'] for v in values if v != row]))}
                 for row in values] if len(values) > 1 else []
    return {'n_independent_units': len(values), 'unknown_unit_recordings': [x.get('recording_id') for x in items if not known_identity(x.get('unit_id'))], 'unit_values': values, 'equal_unit_mean': mean,
            'min_unit_value': min(estimates) if estimates else None, 'max_unit_value': max(estimates) if estimates else None,
            'leave_one_unit_out': influence, 'uncertainty': 'No window-iid standard errors or causal probability computed.'}


def _require_numeric_controls(rows, controls, backend_name):
    for row in rows:
        for name in controls:
            value = row['values'].get(name)
            if value is not None and (isinstance(value, (str, bool)) or type(value) not in (int, float)):
                raise Unsupported(
                    f'{backend_name} requires numeric controls; encode {name!r} numerically or use binary_outcome_association'
                )


def association(request, task, rows):
    _require_numeric_controls(rows, task['controls'], 'adjusted_association')
    names = [task['exposure']] + task['controls']
    yname = task['outcome']
    results = []
    for recording, sample in sorted(grouped(rows).items()):
        valid = [r for r in sample if all(r['values'].get(k) is not None for k in names + [yname])]
        included_indices = {r['_row_index'] for r in valid}
        result = {'recording_id': recording, 'unit_id': sample[0]['unit_id'],
                  'included_rows': [r['_row_index'] for r in valid],
                  'excluded_rows': [r['_row_index'] for r in sample if r['_row_index'] not in included_indices]}
        try:
            beta, diagnostics = fit([[r['values'][n] for n in names] for r in valid], [r['values'][yname] for r in valid])
            result.update(status='executed', coefficient=float(beta[1]),
                          coefficients=dict(zip(['intercept'] + names, map(float, beta))), diagnostics=diagnostics)
        except Unsupported as exc:
            result.update(status='unsupported', reason=str(exc))
        except Exception as exc:
            result.update(status='failed', error_type=type(exc).__name__, reason=str(exc))
        results.append(result)
    return {'claim_type': 'association', 'recordings': results, 'summary': summarize_units(results, 'coefficient'),
            'coefficient_unit': request['variables'][yname]['unit'] + ' / ' + request['variables'][task['exposure']]['unit'],
            'validation': {'status': 'executed', 'kind': 'per-recording fit, heterogeneity and leave-one-unit-out influence',
                           'out_of_sample_prediction': 'not_requested'},
            'limitations': ['Linear conditional association, not intervention effect.',
                            'Complete-case selection and an asserted control set do not establish exchangeability.',
                            'Residual lag1 correlation is descriptive across retained adjacent observations; inspect gaps.']}


class LaggedExample(NamedTuple):
    target_index: int
    baseline_features: list
    expanded_features: list
    outcome: float
    target_row: int
    feature_row: int


def unit_holdouts(recordings, examples_by_recording, min_test_rows):
    """Score all declared units using only regular-grid examples from other units for fitting."""
    import numpy as np
    by_unit = defaultdict(list)
    for recording in recordings:
        if known_identity(recording['unit_id']):
            by_unit[recording['unit_id']].append(recording)
    heldout = []
    for unit, target in sorted(by_unit.items()):
        training = []
        training_units = []
        training_recording_ids = []
        for other, members in sorted(by_unit.items()):
            if other != unit:
                available = [member['recording_id'] for member in members
                             if examples_by_recording.get(member['recording_id'])]
                if available:
                    training_units.append(other)
                    training_recording_ids.extend(available)
                    training.extend(x for recording in available for x in examples_by_recording[recording])
        eligible, excluded = [], []
        for member in target:
            recording = member['recording_id']
            examples = examples_by_recording.get(recording)
            if examples is None:
                excluded.append({'recording_id': recording, 'reason': member['reason']})
            elif len(examples) < min_test_rows:
                excluded.append({'recording_id': recording, 'reason': 'Too few complete lagged rows for scoring',
                                 'complete_rows': len(examples), 'min_test_rows': min_test_rows})
            else:
                eligible.append((recording, examples))
        entry = {'unit_id': unit, 'training_units': training_units, 'recordings': [], 'excluded_recordings': excluded}
        try:
            if not eligible:
                raise Unsupported('No recording in the held-out unit has sufficient usable lagged examples')
            if not training:
                raise Unsupported('No other known independent unit has usable lagged training examples')
            training_outcomes = [x.outcome for x in training]
            baseline, _ = fit([x.baseline_features for x in training], training_outcomes)
            expanded, _ = fit([x.expanded_features for x in training], training_outcomes)
            entry['training_recording_ids'] = training_recording_ids
            for recording, examples in eligible:
                y = np.asarray([x.outcome for x in examples])
                errors = []
                for beta, inputs in [(baseline, [x.baseline_features for x in examples]),
                                     (expanded, [x.expanded_features for x in examples])]:
                    features = np.column_stack([np.ones(len(y)), inputs])
                    errors.append(finite_number(np.mean((y - features @ beta) ** 2), 'held-out-unit MSE'))
                entry['recordings'].append({'recording_id': recording, 'delta_mse': errors[0] - errors[1],
                                            'test_rows': [x.target_row for x in examples],
                                            'test_feature_rows': [x.feature_row for x in examples]})
            entry['status'] = 'partial' if excluded else 'executed'
        except Unsupported as exc:
            entry.update(status='unsupported', reason=str(exc))
        except Exception as exc:
            entry.update(status='failed', error_type=type(exc).__name__, reason=str(exc))
        heldout.append(entry)
    return heldout


def prediction(request, task, rows):
    _require_numeric_controls(rows, task['controls'], 'lagged_prediction')
    import numpy as np
    config = task.get('prediction', {})
    require_keys(config, ['step_s','lag_steps','train_fraction','min_test_rows'], ['step_s','lag_steps','train_fraction','min_test_rows','gap_steps'], 'prediction configuration')
    step = finite_number(config.get('step_s'), 'prediction step_s', positive=True)
    lag = integer(config.get('lag_steps'), 'lag_steps')
    fraction = finite_number(config.get('train_fraction'), 'train_fraction')
    if not 0 < fraction < 1:
        raise ValueError('train_fraction must lie strictly between 0 and 1')
    gap = integer(config.get('gap_steps', lag), 'gap_steps', minimum=lag)
    min_test = integer(config.get('min_test_rows'), 'min_test_rows')
    examples_by_recording, results = {}, []
    for recording, sample in sorted(grouped(rows).items()):
        result = {'recording_id': recording, 'unit_id': sample[0]['unit_id']}
        try:
            if any(not math.isclose(b['time_s'] - a['time_s'], step, rel_tol=1e-7, abs_tol=step * 1e-9)
                   for a, b in zip(sample, sample[1:])):
                raise Unsupported('Predictive backend requires a regular grid within each recording; no automatic resampling')
            examples = []
            for i in range(lag, len(sample)):
                past, current = sample[i-lag], sample[i]
                base = [past['values'].get(task['outcome'])] + [past['values'].get(k) for k in task['controls']]
                x, y = past['values'].get(task['exposure']), current['values'].get(task['outcome'])
                if any(v is None for v in base + [x, y]):
                    continue
                examples.append(LaggedExample(i, base, base + [x], y, current['_row_index'], past['_row_index']))
            # A recording can be scored by an external model even if its own fit is rank deficient.
            examples_by_recording[recording] = examples
            cutoff = int(len(sample) * fraction)
            train = [v for v in examples if v.target_index < cutoff]
            test = [v for v in examples if v.target_index >= cutoff + gap]
            if len(test) < min_test:
                raise Unsupported('Too few held-out rows after the temporal gap')
            training_outcomes = [v.outcome for v in train]
            b0, d0 = fit([v.baseline_features for v in train], training_outcomes)
            b1, d1 = fit([v.expanded_features for v in train], training_outcomes)
            test_outcomes = np.array([v.outcome for v in test])
            def mse(beta, features):
                design = np.column_stack([np.ones(len(test)), features])
                return finite_number(float(np.mean((test_outcomes - design @ beta) ** 2)), 'held-out MSE; rescale through a reviewed unit mapping if necessary')
            mse0 = mse(b0, [v.baseline_features for v in test])
            mse1 = mse(b1, [v.expanded_features for v in test])
            included_indices = {row for v in train + test for row in (v.target_row, v.feature_row)}
            result.update(status='executed', train_rows=[v.target_row for v in train],
                          train_feature_rows=[v.feature_row for v in train], test_rows=[v.target_row for v in test],
                          test_feature_rows=[v.feature_row for v in test],
                          excluded_or_gap_rows=[r['_row_index'] for r in sample if r['_row_index'] not in included_indices],
                          baseline_mse=mse0, expanded_mse=mse1, delta_mse=mse0-mse1,
                          training_diagnostics={'baseline': d0, 'expanded': d1})
        except Unsupported as exc:
            result.update(status='unsupported', reason=str(exc))
        except Exception as exc:
            result.update(status='failed', error_type=type(exc).__name__, reason=str(exc))
        results.append(result)
    heldout = unit_holdouts(results, examples_by_recording, min_test)
    if not heldout:
        heldout.append({'status': 'unsupported', 'reason': 'Independent-unit holdout needs known independent units and usable recordings'})
    uncertainty = request.get('relative_clock_uncertainty_s')
    if uncertainty is not None:
        uncertainty = finite_number(uncertainty, 'relative_clock_uncertainty_s')
        if uncertainty < 0:
            raise ValueError('Clock uncertainty cannot be negative')
    return {'claim_type': 'incremental_prediction', 'recordings': results, 'summary': summarize_units(results, 'delta_mse'),
            'held_out_units': heldout, 'nominal_lag_s': step * lag,
            'lagged_example_rows': {recording: {'target_rows': [v.target_row for v in examples],
                                                'feature_rows': [v.feature_row for v in examples]}
                                    for recording, examples in examples_by_recording.items() if examples},
            'timing_interpretation': 'not_resolved' if uncertainty is None or uncertainty >= step * lag else 'clock_bound_declared',
            'validation': {'status': 'executed' if all(r['status']=='executed' for r in results+heldout) else 'partial',
                           'kind': 'forward temporal holdout with gap and leave-one-independent-unit-out',
                           'temporal_holdout_statuses': dict(Counter(r['status'] for r in results)),
                           'unit_holdout_statuses': dict(Counter(r['status'] for r in heldout))},
            'limitations': ['Positive delta MSE is incremental predictive information, not causation or a physical response delay.',
                            'Models and lags must be fixed before validation; selection on these scores needs a new outer holdout.',
                            'Cross-unit fits weight training rows equally; testing reports every recording without pooling units.']}


def unresolved_randomized_design(design, recordings, excluded_units):
    """Screen declared prerequisites; substantive design review still belongs to the investigator."""
    fields = ('assignment_evidence', 'estimand', 'population', 'time_horizon',
              'carryover_assessment', 'interference_assessment', 'missingness_assessment')
    # Normalize the small vocabulary this screen understands. Preserve the original
    # evidence in the configuration returned to the reviewer.
    spelling = str.maketrans('隨機狀態證據錄無沒適詳暫評為：', '随机状态证据录无没适详暂评为:')
    assignment_label = (r'(?:randomization|assignment|allocation)(?: status| method| evidence)?'
                        r'|随机(?:化|分配)(?:状态|方式|证据|依据)?')
    incompatible_assignment = (
        r'\b(?:not randomized|not randomly (?:assigned|allocated)|nonrandom(?:ized)?)\b',
        r'\bno (?:record|evidence) of (?:randomization|random(?:ized)? (?:assignment|allocation))\b'
        r'(?!\s+(?:errors?|failures?|violations?|bias|imbalance)\b)',
        r'\bno (?:randomization|random (?:assignment|allocation))'
        r'(?=$|[.;,:]|\s+(?:was|is|for|in|record|log|evidence)\b)',
        r'\b(?:randomization|assignment)(?: status| method| evidence)? (?:is |was )?(?:unknown|unavailable|not recorded|not documented|missing)\b',
        r'(?:未随机|非随机|没有随机分配|随机(?:化|分配)(?:状态|方式|证据|依据)?(?:为)?(?:未知|缺失|未记录|未提供))',
    )
    unresolved = []
    for field in fields:
        value = design.get(field)
        if not isinstance(value, str):
            unresolved.append(field)
            continue
        note = ' '.join(value.casefold().split()).translate(spelling).strip(' .:;!?。；！？<>[]()')
        if field.endswith('_assessment'):
            # An inapplicable risk can be a substantive assessment. Test the
            # explanation itself for an empty or unresolved value.
            note = re.sub(r'^(?:not applicable|n/a|不适用)(?:\s*[:,，;；-]\s*|\s+because\s+)', '', note)
        if field == 'assignment_evidence':
            note = re.sub(r'non[- ]random', 'nonrandom', note.replace('randomis', 'randomiz'))
            note = re.sub(rf'^(?:{assignment_label})\s*[:=]\s*', '', note)
        if (not known_identity(note) or note in {'-', '--', 'pending', 'missing', 'no evidence', '无', '缺失'}
                or re.match(r'^(?:replace_|(?:todo|tbd)(?:\b|_)|(?:unknown|unavailable|unverified|undocumented|n/a)\b|'
                            r'not (?:applicable|available|assessed|recorded|provided|known|verified|documented)\b|'
                            r'未知|不清楚|不详|待定|待填|未提供|暂无|不适用|未评估)', note)):
            unresolved.append(field)
        elif field == 'assignment_evidence' and any(re.search(pattern, note) for pattern in incompatible_assignment):
            unresolved.append(field)
    if design.get('assignment_unit') != 'independent_pair':
        unresolved.append('assignment_unit')
    if 'assignment_status' in design and design['assignment_status'] != 'documented':
        unresolved.append('assignment_status')
    if design.get('assignment_model') != 'independent_fair_pair_swaps':
        unresolved.append('assignment_model')
    assigned = design.get('assigned_recording_ids')
    if (not isinstance(assigned, list) or not assigned or any(not known_identity(r) for r in assigned)
            or len(set(assigned)) != len(assigned) or set(assigned) != {r['recording_id'] for r in recordings}):
        unresolved.append('assigned_recording_ids')
    if (design.get('analysis_set') != 'complete_prespecified' or excluded_units
            or any(r['status'] != 'executed' or r.get('excluded_rows') for r in recordings)):
        unresolved.append('analysis_set')
    return unresolved


def paired_contrast(request, task, rows):
    import itertools
    import numpy as np
    if any(not known_identity(r['unit_id']) for r in rows):
        raise Unsupported('Paired comparison needs actual independent pair identities; per-recording association remains available')
    xname, yname = task['exposure'], task['outcome']
    recordings, by_unit = [], defaultdict(lambda: {0: [], 1: []})
    for recording, sample in sorted(grouped(rows).items()):
        treatments = {r['values'].get(xname) for r in sample}
        result = {'recording_id': recording, 'unit_id': sample[0]['unit_id'], 'n_rows': len(sample)}
        valid = [r for r in sample if r['values'].get(yname) is not None]
        if len(treatments) != 1 or not treatments <= {0, 1} or not valid:
            result.update(status='unsupported', reason='Need a constant binary assigned exposure and observed outcome per recording')
        else:
            treatment = int(next(iter(treatments)))
            result.update(status='executed', treatment=treatment, mean=float(np.mean([r['values'][yname] for r in valid])),
                          included_rows=[r['_row_index'] for r in valid],
                          excluded_rows=[r['_row_index'] for r in sample if r['values'].get(yname) is None])
            by_unit[result['unit_id']][treatment].append(result)
        recordings.append(result)
    pairs, excluded = [], []
    for unit in sorted({r['unit_id'] for r in rows}):
        conditions = by_unit[unit]
        unit_rows = [r for r in rows if r['unit_id'] == unit]
        if any(len({r['values'].get(c) for r in unit_rows}) != 1 or unit_rows[0]['values'].get(c) is None for c in task['controls']):
            excluded.append({'unit_id': unit, 'reason': 'Matched controls are missing or vary within the independent pair'})
        elif not conditions[0] or not conditions[1]:
            excluded.append({'unit_id': unit, 'reason': 'Missing an observed control or exposed recording'})
        else:
            control = float(np.mean([r['mean'] for r in conditions[0]]))
            exposed = float(np.mean([r['mean'] for r in conditions[1]]))
            pairs.append({'unit_id': unit, 'status': 'executed', 'control_mean': control, 'exposed_mean': exposed,
                          'difference': exposed-control, 'recording_ids': [r['recording_id'] for group in conditions.values() for r in group]})
    design = task.get('design', {'type': 'observational_paired'})
    kind = design.get('type')
    if kind not in {'observational_paired', 'randomized_paired'}:
        raise Unsupported('Choose another backend for this identification design')
    summary = summarize_units(pairs, 'difference')
    p_value = None
    inference = {'status': 'not_identified', 'reason': 'Observed matched contrast does not establish exchangeability.'}
    if kind == 'randomized_paired':
        unresolved = unresolved_randomized_design(design, recordings, excluded)
        differences = [r['difference'] for r in pairs]
        if unresolved:
            inference = {'status': 'not_identified', 'reason': 'The declared paired randomization design has unresolved prerequisites',
                         'unresolved_fields': unresolved}
        elif len(differences) < 2:
            inference = {'status': 'unsupported', 'reason': 'Exact randomization backend supports 2..16 independent pairs; no silent approximation.'}
        elif len(differences) <= 16:
            observed = abs(float(np.mean(differences)))
            extreme = sum(abs(float(np.mean(np.asarray(differences)*signs))) >= observed*(1-1e-12)
                          for signs in itertools.product([-1, 1], repeat=len(differences)))
            p_value = extreme / (2 ** len(differences))
            inference = {'status': 'executed', 'method': 'exact independent-pair sign randomization',
                         'null': 'Sharp null of no treatment effect under the declared paired assignment',
                         'two_sided_statistic': 'absolute equal-pair mean difference', 'permutations': 2 ** len(differences),
                         'identification': 'conditional_on_declared_design', 'assumptions_verified_by_software': False}
        elif 'mc_permutations' not in design or 'seed' not in design:
            inference = {'status': 'unsupported', 'reason': 'Exact randomization backend supports 2..16 independent pairs; no silent approximation. '
                         'Declare explicit mc_permutations (1000..200000) and seed (>= 0) in design for Monte Carlo paired randomization.'}
        else:
            mc_perm = design['mc_permutations']
            mc_seed = design['seed']
            if type(mc_perm) is not int or not (1000 <= mc_perm <= 200000):
                raise ValueError('design.mc_permutations must be an integer in [1000, 200000]')
            if type(mc_seed) is not int or mc_seed < 0:
                raise ValueError('design.seed must be an integer >= 0')
            diffs = np.asarray(differences, dtype=float)
            n_pairs = len(differences)
            observed_stat = float(np.mean(diffs))
            max_abs = float(np.max(np.abs(diffs)))
            if max_abs == 0.0:
                count_ge = mc_perm
            else:
                scaled_diffs = diffs / max_abs
                threshold = abs(float(np.mean(scaled_diffs))) * (1.0 - 1e-12)
                rng = np.random.default_rng(mc_seed)
                count_ge = 0
                remaining = mc_perm
                while remaining > 0:
                    batch = min(10000, remaining)
                    signs = rng.integers(0, 2, size=(batch, n_pairs), dtype=np.int8) * 2 - 1
                    sim_means = (signs.astype(np.float64) @ scaled_diffs) / n_pairs
                    count_ge += int(np.sum(np.abs(sim_means) >= threshold))
                    remaining -= batch
            p_value = (1 + count_ge) / (1 + mc_perm)
            inference = {
                'status': 'executed',
                'method': 'monte_carlo_paired_randomization',
                'exact': False,
                'n_pairs': n_pairs,
                'mc_permutations': mc_perm,
                'seed': mc_seed,
                'observed_stat': observed_stat,
                'count_extreme': count_ge,
                'p_value': p_value,
                'monte_carlo_se': math.sqrt(p_value * (1.0 - p_value) / mc_perm),
                'null': 'Sharp null of no treatment effect under the declared paired assignment',
                'two_sided_statistic': 'absolute equal-pair mean difference',
                'identification': 'conditional_on_declared_design',
                'assumptions_verified_by_software': False,
            }
    return {'claim_type': 'intervention_effect' if inference['status'] == 'executed' else 'association',
            'recordings': recordings, 'pairs': pairs, 'excluded_units': excluded, 'summary': summary,
            'design': design, 'inference': inference, 'p_value': p_value,
            'validation': {'status': 'executed', 'kind': 'per-recording summaries, pair heterogeneity and leave-one-pair-out influence'},
            'limitations': ['Independent pair identities and assignment evidence need substantive review.',
                            'No causal conclusion from matching alone; complete-case pair selection can change the target population.',
                            'Equal rows within recordings, equal recordings within conditions, equal independent pairs.']}


def binned_nonlinear_association(request, task, rows):
    import numpy as np
    if task['controls']:
        raise Unsupported('binned_nonlinear_association currently supports unadjusted or pre-stratified exposures; pass empty controls or stratify recordings')
    binning = task.get('binning')
    if not isinstance(binning, dict):
        raise ValueError('binned_nonlinear_association requires a binning configuration object')
    mode = binning.get('mode')
    if mode == 'edges':
        require_keys(binning, ['mode', 'edges'], ['mode', 'edges', 'min_bin_rows'], 'binning configuration')
        raw_edges = binning['edges']
        if not isinstance(raw_edges, list) or len(raw_edges) < 3:
            raise ValueError('binning.edges must be a list of at least 3 strictly increasing finite numbers')
        edges = [finite_number(v, 'binning edge') for v in raw_edges]
        if any(b <= a for a, b in zip(edges, edges[1:])):
            raise ValueError('binning.edges must be strictly increasing')
    elif mode == 'quantiles':
        require_keys(binning, ['mode', 'n_bins'], ['mode', 'n_bins', 'min_bin_rows'], 'binning configuration')
        n_bins = integer(binning['n_bins'], 'binning.n_bins', minimum=2)
        if n_bins > 20:
            raise ValueError('binning.n_bins must be an integer in [2, 20]')
    else:
        raise ValueError("binning.mode must be 'edges' or 'quantiles'")
    min_bin_rows = integer(binning.get('min_bin_rows', 3), 'binning.min_bin_rows', minimum=1)
    xname, yname = task['exposure'], task['outcome']
    results = []
    for recording, sample in sorted(grouped(rows).items()):
        valid = [r for r in sample if r['values'].get(xname) is not None and r['values'].get(yname) is not None]
        included_indices = {r['_row_index'] for r in valid}
        result = {
            'recording_id': recording,
            'unit_id': sample[0]['unit_id'],
            'included_rows': [r['_row_index'] for r in valid],
            'excluded_rows': [r['_row_index'] for r in sample if r['_row_index'] not in included_indices],
        }
        try:
            if not valid:
                raise Unsupported('No complete observations available for binning')
            xs = [r['values'][xname] for r in valid]
            if mode == 'edges':
                bin_edges = edges
            else:
                raw_q = np.quantile(np.asarray(xs, dtype=float), np.linspace(0.0, 1.0, n_bins + 1))
                bin_edges = [float(raw_q[0])]
                for edge in raw_q[1:]:
                    edge_f = float(edge)
                    if edge_f > bin_edges[-1]:
                        bin_edges.append(edge_f)
                if len(bin_edges) < 2:
                    raise Unsupported('Exposure has insufficient distinct values to form multiple bins')
            n_intervals = len(bin_edges) - 1
            buckets = [[] for _ in range(n_intervals)]
            out_of_range_rows = []
            for r in valid:
                xv = r['values'][xname]
                yv = r['values'][yname]
                if xv < bin_edges[0] or xv > bin_edges[-1]:
                    out_of_range_rows.append(r['_row_index'])
                    continue
                placed = False
                for idx in range(n_intervals):
                    lo, hi = bin_edges[idx], bin_edges[idx + 1]
                    if (lo <= xv < hi) or (idx == n_intervals - 1 and lo <= xv <= hi):
                        buckets[idx].append((xv, yv))
                        placed = True
                        break
                if not placed:
                    out_of_range_rows.append(r['_row_index'])
            valid_bins = []
            sparse_bins = []
            for idx, pairs_xy in enumerate(buckets):
                lo, hi = float(bin_edges[idx]), float(bin_edges[idx + 1])
                if len(pairs_xy) < min_bin_rows:
                    sparse_bins.append({'bin_index': idx, 'lo': lo, 'hi': hi, 'n': len(pairs_xy)})
                    continue
                bx = np.asarray([p[0] for p in pairs_xy], dtype=float)
                by = np.asarray([p[1] for p in pairs_xy], dtype=float)
                valid_bins.append({
                    'bin_index': idx,
                    'lo': lo,
                    'hi': hi,
                    'n': len(pairs_xy),
                    'exposure_mean': finite_number(float(np.mean(bx)), 'bin exposure_mean'),
                    'outcome_mean': finite_number(float(np.mean(by)), 'bin outcome_mean'),
                    'outcome_median': finite_number(float(np.median(by)), 'bin outcome_median'),
                    'outcome_min': finite_number(float(np.min(by)), 'bin outcome_min'),
                    'outcome_max': finite_number(float(np.max(by)), 'bin outcome_max'),
                })
            result['bins'] = valid_bins
            result['sparse_bins'] = sparse_bins
            result['out_of_range_rows'] = out_of_range_rows
            if len(valid_bins) < 2:
                result.update(
                    status='unsupported',
                    adjacent_slopes=[],
                    monotonicity='insufficient_bins',
                    endpoint_delta=None,
                    reason='Fewer than 2 bins meet min_bin_rows',
                )
            else:
                slopes = []
                deltas = []
                for b0, b1 in zip(valid_bins, valid_bins[1:]):
                    dx = b1['exposure_mean'] - b0['exposure_mean']
                    dy = b1['outcome_mean'] - b0['outcome_mean']
                    if dx <= 0:
                        raise Unsupported('Adjacent bins do not have strictly increasing mean exposure')
                    slopes.append({
                        'from_bin': b0['bin_index'],
                        'to_bin': b1['bin_index'],
                        'delta_exposure': finite_number(dx, 'delta_exposure'),
                        'delta_outcome': finite_number(dy, 'delta_outcome'),
                        'slope': finite_number(dy / dx, 'adjacent bin slope'),
                    })
                    deltas.append(dy)
                scale_y = max(max(abs(b['outcome_mean']) for b in valid_bins), 1.0)
                tol = 1e-12 * scale_y
                has_pos = any(d > tol for d in deltas)
                has_neg = any(d < -tol for d in deltas)
                if not has_pos and not has_neg:
                    monotonicity = 'flat'
                elif has_pos and not has_neg:
                    monotonicity = 'increasing'
                elif has_neg and not has_pos:
                    monotonicity = 'decreasing'
                else:
                    monotonicity = 'non_monotonic'
                endpoint_delta = finite_number(valid_bins[-1]['outcome_mean'] - valid_bins[0]['outcome_mean'], 'endpoint_delta')
                result.update(
                    status='executed',
                    adjacent_slopes=slopes,
                    monotonicity=monotonicity,
                    endpoint_delta=endpoint_delta,
                )
        except Unsupported as exc:
            result.setdefault('bins', [])
            result.setdefault('sparse_bins', [])
            result.setdefault('out_of_range_rows', [])
            result.setdefault('adjacent_slopes', [])
            result.update(status='unsupported', monotonicity='insufficient_bins', endpoint_delta=None, reason=str(exc))
        except Exception as exc:
            result.update(status='failed', error_type=type(exc).__name__, reason=str(exc))
        results.append(result)
    rec_statuses = {r['status'] for r in results}
    val_status = 'executed' if rec_statuses == {'executed'} else 'partial' if 'executed' in rec_statuses else 'unsupported'
    return {
        'claim_type': 'association',
        'binning': {'mode': mode, 'min_bin_rows': min_bin_rows, **({'edges': edges} if mode == 'edges' else {'n_bins': n_bins})},
        'recordings': results,
        'summary': summarize_units(results, 'endpoint_delta'),
        'outcome_unit': request['variables'][yname]['unit'],
        'exposure_unit': request['variables'][xname]['unit'],
        'validation': {
            'status': val_status,
            'kind': 'per-recording binned nonlinear profile, heterogeneity and leave-one-unit-out influence',
            'out_of_sample_prediction': 'not_requested',
        },
        'limitations': [
            'Descriptive binned nonlinear association profile only; not an intervention or causal effect.',
            'No window-iid p-values or parametric confidence intervals are computed.',
            'Bin edges, quantile boundaries and minimum bin row thresholds shape the observed profile and endpoint delta.',
            'Unadjusted or pre-stratified exposures only; within-recording confounding is not adjusted.',
        ],
    }


def _stratum_key(value):
    if isinstance(value, bool):
        return ('bool', int(value))
    if isinstance(value, str):
        return ('str', value)
    return ('number', float(value))


def binary_outcome_association(request, task, rows):
    yname, xname, controls = task['outcome'], task['exposure'], task['controls']
    for row in rows:
        yv = row['values'].get(yname)
        if yv is not None and yv not in (0.0, 1.0):
            raise Unsupported('binary_outcome_association requires 0/1 outcome values')
    for row in rows:
        xv = row['values'].get(xname)
        if xv is not None and xv not in (0.0, 1.0):
            raise Unsupported('binary_outcome_association requires binary 0/1 exposure values; '
                              'binarize the exposure explicitly or use binned_nonlinear_association')
    results = []
    for recording, sample in sorted(grouped(rows).items()):
        valid = [r for r in sample if all(r['values'].get(k) is not None for k in [xname, yname] + controls)]
        included_indices = {r['_row_index'] for r in valid}
        result = {
            'recording_id': recording,
            'unit_id': sample[0]['unit_id'],
            'included_rows': [r['_row_index'] for r in valid],
            'excluded_rows': [r['_row_index'] for r in sample if r['_row_index'] not in included_indices],
        }
        try:
            if not controls:
                exposed = [int(r['values'][yname]) for r in valid if r['values'][xname] == 1.0]
                unexposed = [int(r['values'][yname]) for r in valid if r['values'][xname] == 0.0]
                n_exp, n_unexp = len(exposed), len(unexposed)
                if n_exp < 1 or n_unexp < 1:
                    result.update(
                        status='unsupported',
                        n_exposed=n_exp,
                        n_unexposed=n_unexp,
                        reason='Both exposed (1) and unexposed (0) arms must be nonempty',
                    )
                else:
                    y_exp, y_unexp = sum(exposed), sum(unexposed)
                    rate_exp = y_exp / n_exp
                    rate_unexp = y_unexp / n_unexp
                    rd = rate_exp - rate_unexp
                    rr = None if rate_unexp == 0.0 else rate_exp / rate_unexp
                    result.update(
                        status='executed',
                        stratification='none',
                        n_exposed=n_exp,
                        n_unexposed=n_unexp,
                        events_exposed=y_exp,
                        events_unexposed=y_unexp,
                        rate_exposed=float(rate_exp),
                        rate_unexposed=float(rate_unexp),
                        risk_difference=float(rd),
                        risk_ratio=None if rr is None else float(rr),
                    )
            else:
                strata_map = defaultdict(list)
                for r in valid:
                    skey = tuple(_stratum_key(r['values'][c]) for c in controls)
                    strata_map[skey].append(r)
                n_total_strata = len(strata_map)
                if n_total_strata > 50:
                    raise Unsupported(
                        f'Too many distinct control strata ({n_total_strata} > 50) in recording {recording}; '
                        'use discrete low-cardinality controls rather than continuous variables'
                    )
                strata_summary = []
                excluded_single_arm_rows = []
                total_w = 0.0
                weighted_rd = 0.0
                n_comparable = 0
                for skey in sorted(strata_map):
                    srows = strata_map[skey]
                    exp_y = [int(r['values'][yname]) for r in srows if r['values'][xname] == 1.0]
                    unexp_y = [int(r['values'][yname]) for r in srows if r['values'][xname] == 0.0]
                    n1, y1 = len(exp_y), sum(exp_y)
                    n0, y0 = len(unexp_y), sum(unexp_y)
                    entry = {
                        'controls': {c: srows[0]['values'][c] for c in controls},
                        'n1': n1,
                        'y1': y1,
                        'n0': n0,
                        'y0': y0,
                    }
                    if n1 >= 1 and n0 >= 1:
                        r1 = y1 / n1
                        r0 = y0 / n0
                        rd_k = r1 - r0
                        w_k = (n1 * n0) / (n1 + n0)
                        total_w += w_k
                        weighted_rd += w_k * rd_k
                        n_comparable += 1
                        entry.update(
                            comparable=True,
                            rate_exposed=float(r1),
                            rate_unexposed=float(r0),
                            risk_difference=float(rd_k),
                            mh_weight=float(w_k),
                        )
                    else:
                        entry['comparable'] = False
                        excluded_single_arm_rows.extend(r['_row_index'] for r in srows)
                    strata_summary.append(entry)
                excluded_single_arm_rows.sort()
                if n_comparable == 0:
                    result.update(
                        status='unsupported',
                        stratification='mantel_haenszel',
                        n_total_strata=n_total_strata,
                        n_comparable_strata=0,
                        excluded_single_arm_rows=excluded_single_arm_rows,
                        strata=strata_summary,
                        reason='No control stratum contains both exposed (1) and unexposed (0) observations',
                    )
                else:
                    mh_rd = weighted_rd / total_w
                    result.update(
                        status='executed',
                        stratification='mantel_haenszel',
                        n_total_strata=n_total_strata,
                        n_comparable_strata=n_comparable,
                        excluded_single_arm_rows=excluded_single_arm_rows,
                        strata=strata_summary,
                        risk_difference=float(mh_rd),
                    )
        except Unsupported as exc:
            result.update(status='unsupported', reason=str(exc))
        except Exception as exc:
            result.update(status='failed', error_type=type(exc).__name__, reason=str(exc))
        results.append(result)
    rec_statuses = {r['status'] for r in results}
    val_status = 'executed' if rec_statuses == {'executed'} else 'partial' if 'executed' in rec_statuses else 'unsupported'
    return {
        'claim_type': 'association',
        'stratified': bool(controls),
        'recordings': results,
        'summary': summarize_units(results, 'risk_difference'),
        'outcome_unit': request['variables'][yname]['unit'],
        'exposure_unit': request['variables'][xname]['unit'],
        'validation': {
            'status': val_status,
            'kind': ('per-recording Mantel-Haenszel stratified binary risk difference, heterogeneity and leave-one-unit-out influence'
                     if controls else
                     'per-recording binary risk difference and risk ratio, heterogeneity and leave-one-unit-out influence'),
            'out_of_sample_prediction': 'not_requested',
        },
        'limitations': [
            'Descriptive binary outcome association (risk difference), not an intervention or causal effect.',
            'No window-iid p-values or parametric confidence intervals are computed.',
            'Complete-case selection and discrete stratification do not establish exchangeability or rule out unmeasured confounding.',
            'Single-arm control strata cannot inform the stratified Mantel-Haenszel contrast and are reported in excluded_single_arm_rows.',
        ],
    }


BACKENDS = {
    'adjusted_association': association,
    'lagged_prediction': prediction,
    'paired_contrast': paired_contrast,
    'binned_nonlinear_association': binned_nonlinear_association,
    'binary_outcome_association': binary_outcome_association,
}
METHODS = BACKENDS


def analyze(request, data):
    require_keys(request, ['schema_version', 'question', 'scope', 'independent_unit_definition', 'observation_weighting', 'variables', 'analyses', 'multiplicity'],
                 ['schema_version', 'question', 'scope', 'data', 'independent_unit_definition', 'observation_weighting', 'variables',
                  'analyses', 'multiplicity', 'relative_clock_uncertainty_s'], 'causal investigation request')
    if type(request['schema_version']) is not int or request['schema_version'] != 1:
        raise ValueError('Unsupported causal request schema')
    rows = load_rows(data)
    tasks = request['analyses']
    if not isinstance(tasks, list) or not tasks:
        raise ValueError('Provide analysis tasks')
    ids = [text(t.get('id'), 'analysis id') for t in tasks]
    if len(set(ids)) != len(ids):
        raise ValueError('Analysis ids must be unique')
    results = []
    for task in tasks:
        output = {'id': task['id'], 'requested_method': task.get('method'), 'configuration': task, 'attempts': []}
        try:
            require_keys(task, ['id', 'method', 'outcome', 'exposure', 'controls', 'assumptions'],
                         ['id', 'method', 'outcome', 'exposure', 'controls', 'assumptions', 'control_rationale',
                          'mode', 'prediction', 'design', 'fallback', 'binning'], 'analysis task')
            if not isinstance(task['controls'], list):
                raise ValueError('controls must be an explicit list, including when empty')
            if task.get('mode', 'execute') not in {'execute', 'plan'}:
                raise ValueError('mode must be execute or plan')
            if task.get('mode') == 'plan':
                output.update(status='planned', reason='Not executed by request')
                results.append(output)
                continue
            prepare(request, task, rows)
            for method in [task['method']] + ([task['fallback']] if task.get('fallback') else []):
                try:
                    if method not in BACKENDS:
                        raise Unsupported('Backend is not implemented here: ' + str(method))
                    result = BACKENDS[method](request, task, rows)
                    statuses = {r['status'] for r in result['recordings'] + result.get('held_out_units', [])}
                    inference = result.get('inference', {})
                    if result.get('excluded_units') or inference.get('status') == 'unsupported' or inference.get('unresolved_fields'):
                        statuses.add('unsupported')
                    if statuses == {'executed'}:
                        status = 'executed'
                    elif statuses.intersection({'executed', 'partial'}):
                        status = 'partial'
                    else:
                        status = 'failed' if 'failed' in statuses else 'unsupported'
                    if method == 'paired_contrast' and not result['pairs']:
                        status = 'unsupported'
                    output.update(status=status, method=method, result=result)
                    output['attempts'].append({'method': method, 'status': status, 'result': result} if status == 'unsupported' else {'method': method, 'status': status})
                    if status == 'unsupported' and method != task.get('fallback') and task.get('fallback'):
                        continue
                    break
                except (Unsupported, ImportError) as exc:
                    output['attempts'].append({'method': method, 'status': 'unsupported', 'reason': str(exc)})
            if 'status' not in output:
                output.update(status='unsupported', reason=output['attempts'][-1]['reason'])
        except Unsupported as exc:
            output.update(status='unsupported', reason=str(exc))
        except Exception as exc:
            output.update(status='failed', error_type=type(exc).__name__, reason=str(exc))
        results.append(output)
    multiplicity = request['multiplicity']
    method = multiplicity.get('method')
    if method not in {'none', 'holm'}:
        raise ValueError('Multiplicity method must be none or holm')
    text(multiplicity.get('rationale'), 'multiplicity rationale')
    families = multiplicity.get('families', {})
    covered = []
    for family, members in families.items():
        text(family, 'family name')
        if not members or not isinstance(members, list) or any(m not in ids for m in members):
            raise ValueError('A test family must declare known analysis ids')
        covered += members
    if len(covered) != len(set(covered)):
        raise ValueError('Declare disjoint test families; do not duplicate tests')
    tested = {r['id']: r for r in results if r.get('result', {}).get('p_value') is not None}
    if tested.keys() - set(covered):
        raise ValueError('Every computed p-value needs a declared test family')
    corrections = []
    for family, members in families.items():
        ordered = sorted((tested[m]['result']['p_value'] if m in tested else 1., m) for m in members)
        running = 0.
        for index, (p, identity) in enumerate(ordered):
            running = max(running, min(1., (len(members)-index)*p))
            corrections.append({'family': family, 'analysis_id': identity, 'p_value': p if identity in tested else None,
                                'adjusted_p_value': running if method == 'holm' and identity in tested else None,
                                'status': 'executed' if identity in tested else 'not_tested',
                                'family_size': len(members)})
    return {'schema_version': 1, 'question': request['question'], 'scope': request['scope'],
            'configuration': request, 'n_recordings': len(grouped(rows)),
            'n_declared_independent_units': len({r['unit_id'] for r in rows if known_identity(r['unit_id'])}),
            'execution_summary': dict(Counter(r['status'] for r in results)), 'analyses': results,
            'has_execution_failures': any(r['status']=='failed' or any(v['status']=='failed' for k in ['recordings','held_out_units'] for v in r.get('result',{}).get(k,[])) for r in results),
            'multiplicity': {'configuration': multiplicity, 'results': corrections,
                             'untested_policy': 'Retain declared family size with conservative p=1 placeholders, never claim they were tested.'},
            'question_answer_status': 'requires_interpretation', 'delivery_quality_status': 'not_checked',
            'causal_truth_verified': False}


if __name__ == '__main__':
    from investigation_io import run_analysis_cli
    result = run_analysis_cli(analyze, __file__, __doc__)
    raise SystemExit(2 if result['has_execution_failures'] else 0)
