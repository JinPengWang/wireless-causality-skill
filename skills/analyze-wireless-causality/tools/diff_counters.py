"""Convert cumulative counter tables into audited interval-delta tables for windowing."""
import argparse
import contextlib
import csv
import math
import tempfile
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path

from common import (canonical_path, ensure_output_safe, finite_number, known_identity,
                    require_keys, resolve_configured_path, sha256, source_paths, write_json)
from field_semantics import SourceSelection, check_artifacts, filter_type, strings, text
from investigation_io import provenance, snapshot_json


VALID_BIT_WIDTHS = {8, 16, 32, 64}
ROLLOVER_POLICIES = {'mark_missing', 'wrap_unsigned'}
FIXED_OUTPUT_COLUMNS = ('interval_start_s', 'interval_end_s', 'dt_s', 'start_source_row', 'end_source_row')


def _cell(value, column):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if type(value) not in (str, int, float, bool) or (isinstance(value, float) and not math.isfinite(value)):
        raise ValueError(f'Adapt non-scalar or nonfinite values in {column}')
    return value


def _series_key(values):
    return tuple((filter_type(v), v) for v in values)


def _parse_decimal(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        try:
            dec = Decimal(raw)
        except InvalidOperation:
            return None
    elif type(value) is int:
        dec = Decimal(value)
    elif type(value) is float:
        if not math.isfinite(value):
            return None
        dec = Decimal(str(value))
    else:
        return None
    if not dec.is_finite():
        return None
    try:
        if not math.isfinite(float(dec)):
            return None
    except OverflowError:
        return None
    return dec


def _format_decimal(value):
    if value == 0:
        return '0'
    normalized = value.normalize()
    _, _, exponent = normalized.as_tuple()
    if -18 <= exponent <= 30:
        return format(normalized, 'f')
    return str(normalized)


def _json_decimal(value):
    if value == value.to_integral_value():
        return int(value)
    return finite_number(value, 'diagnostic value')


def _preview_raw(value):
    if value is None:
        return None
    return str(value)


def _counter_bucket():
    return {'count': 0, 'examples': []}


def _record_example(bucket, example, max_examples):
    bucket['count'] += 1
    if len(bucket['examples']) < max_examples:
        bucket['examples'].append(example)


@contextlib.contextmanager
def _atomic_csv(path):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode='w', encoding='utf-8', newline='',
            dir=target.parent, prefix='write_', suffix='.tmp', delete=False,
        ) as stream:
            temporary = Path(stream.name)
            writer = csv.writer(stream, lineterminator='\n')
            yield writer
        temporary.replace(target)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def _parse_counter_value(raw, spec):
    dec = _parse_decimal(raw)
    if dec is None:
        return None, 'missing_or_nonnumeric_counter'
    if dec < 0:
        return None, 'negative_counter'
    if spec['rollover_policy'] == 'wrap_unsigned' and dec != dec.to_integral_value():
        return None, 'non_integer_unsigned_counter'
    if spec['modulus'] is not None and dec >= spec['modulus']:
        return None, 'out_of_unsigned_range'
    return dec, None


def _validate_request(request):
    required = {'schema_version', 'source', 'series_columns', 'time', 'counters'}
    require_keys(request, required, required | {'carry_columns', 'path_base', 'max_examples'}, 'counter diff request')
    if type(request['schema_version']) is not int or request['schema_version'] != 1:
        raise ValueError('Expected schema_version 1')
    path_base = request.get('path_base', 'request_dir')
    if path_base not in {'request_dir', 'cwd'}:
        raise ValueError("path_base must be 'request_dir' or 'cwd'")
    max_examples = request.get('max_examples', 20)
    if type(max_examples) is not int or max_examples < 1:
        raise ValueError('max_examples must be a positive integer')

    source = request['source']
    require_keys(source, {'path'}, {'path', 'sheet', 'header_row', 'encoding', 'where', 'field_profile'}, 'source')
    text(source['path'], 'source path')

    series_columns = strings(request['series_columns'], 'series_columns', True)
    if len(set(series_columns)) != len(series_columns) or any(c != c.strip() for c in series_columns):
        raise ValueError('series_columns must contain distinct exact column names')

    carry_columns = strings(request.get('carry_columns', []), 'carry_columns')
    if len(set(carry_columns)) != len(carry_columns) or any(c != c.strip() for c in carry_columns):
        raise ValueError('carry_columns must contain distinct exact column names')

    timing = request['time']
    require_keys(timing, {'column', 'scale', 'max_gap_s'}, {'column', 'scale', 'origin', 'max_gap_s'}, 'time')
    time_col = text(timing['column'], 'time column')
    if time_col != time_col.strip():
        raise ValueError('time.column must be an exact stripped column name')
    if time_col in series_columns:
        raise ValueError('time.column must not overlap series_columns')
    time_scale = Decimal(str(finite_number(timing['scale'], 'time scale', positive=True)))
    time_origin = Decimal(str(finite_number(timing.get('origin', 0), 'time origin')))
    max_gap_s = Decimal(str(finite_number(timing['max_gap_s'], 'max_gap_s', positive=True)))

    raw_counters = request['counters']
    if not isinstance(raw_counters, list) or not raw_counters:
        raise ValueError('counters must be a nonempty list')
    counters = []
    for idx, item in enumerate(raw_counters):
        ctx = f'counters[{idx}]'
        require_keys(item, {'column', 'output_column'},
                     {'column', 'output_column', 'bit_width', 'rollover_policy', 'max_wrap_delta'}, ctx)
        col = text(item['column'], ctx + ' column')
        out_col = text(item['output_column'], ctx + ' output_column')
        if col != col.strip() or out_col != out_col.strip():
            raise ValueError(ctx + ' column names must be exact stripped strings')
        policy = item.get('rollover_policy', 'mark_missing')
        if not isinstance(policy, str) or policy not in ROLLOVER_POLICIES:
            raise ValueError(ctx + " rollover_policy must be 'mark_missing' or 'wrap_unsigned'")
        bit_width = item.get('bit_width')
        if bit_width is not None:
            if type(bit_width) is not int or bit_width not in VALID_BIT_WIDTHS:
                raise ValueError(ctx + ' bit_width must be one of 8, 16, 32, 64')
        if policy == 'wrap_unsigned' and bit_width is None:
            raise ValueError(ctx + ' wrap_unsigned requires an explicit bit_width in {8, 16, 32, 64}')
        modulus = Decimal(1 << bit_width) if bit_width is not None else None
        raw_max_wrap = item.get('max_wrap_delta')
        if raw_max_wrap is not None:
            if policy != 'wrap_unsigned':
                raise ValueError(ctx + ' max_wrap_delta is only valid with rollover_policy="wrap_unsigned"')
            if isinstance(raw_max_wrap, bool) or not isinstance(raw_max_wrap, (int, float)):
                raise ValueError(ctx + ' max_wrap_delta must be a positive finite number')
            max_wrap_delta = _parse_decimal(raw_max_wrap)
            if max_wrap_delta is None or max_wrap_delta <= 0:
                raise ValueError(ctx + ' max_wrap_delta must be a positive finite number')
            if max_wrap_delta >= modulus:
                raise ValueError(ctx + ' max_wrap_delta must be less than 2**bit_width')
        else:
            max_wrap_delta = None
        counters.append({
            'column': col,
            'output_column': out_col,
            'bit_width': bit_width,
            'rollover_policy': policy,
            'modulus': modulus,
            'max_wrap_delta': max_wrap_delta,
        })

    output_columns = (
        list(series_columns)
        + list(FIXED_OUTPUT_COLUMNS)
        + [c['output_column'] for c in counters]
        + list(carry_columns)
    )
    if len(set(output_columns)) != len(output_columns):
        raise ValueError('Output CSV columns must be distinct across series_columns, fixed interval columns, '
                         'counter output_columns, and carry_columns')

    return {
        'path_base': path_base,
        'max_examples': max_examples,
        'source': source,
        'series_columns': list(series_columns),
        'carry_columns': list(carry_columns),
        'time_column': time_col,
        'time_scale': time_scale,
        'time_origin': time_origin,
        'max_gap_s': max_gap_s,
        'counters': counters,
        'output_columns': output_columns,
    }


def diff_counters(request, table_output, *, base=None, protected_inputs=(), extra_checksums=None, audit_output=None):
    """Stream cumulative counters into an audited UTF-8 interval-delta CSV."""
    cfg = _validate_request(request)
    path_base = cfg['path_base']
    effective_base = Path.cwd() if path_base == 'cwd' or base is None else Path(base)
    source_path = resolve_configured_path(cfg['source']['path'], request_dir=base, path_base=path_base)
    resolved_source = dict(cfg['source'], path=str(source_path))
    selection = SourceSelection(resolved_source, base=effective_base)

    profile_artifacts = []
    if 'field_profile' in selection.provenance:
        profile = selection.provenance['field_profile']
        profile_artifacts = [profile, *profile['reference_artifacts']]

    all_protected = list(protected_inputs) + [source_path] + [Path(a['path']) for a in profile_artifacts]
    safe_table_output = ensure_output_safe(table_output, all_protected, '.csv')
    if audit_output is not None:
        ensure_output_safe(audit_output, all_protected + [safe_table_output], '.json')
    before = sha256(source_path)

    required_columns = (
        set(cfg['series_columns'])
        | {cfg['time_column']}
        | {c['column'] for c in cfg['counters']}
        | set(cfg['carry_columns'])
    )
    diagnostics = {
        'time_reversals': _counter_bucket(),
        'time_gaps': _counter_bucket(),
        'counter_resets': _counter_bucket(),
        'counter_rollovers': _counter_bucket(),
        'invalid_values': _counter_bucket(),
    }
    per_counter = {
        c['output_column']: {
            'source_column': c['column'],
            'rollover_policy': c['rollover_policy'],
            'bit_width': c['bit_width'],
            'max_wrap_delta': None if c['max_wrap_delta'] is None else _json_decimal(c['max_wrap_delta']),
            'valid_deltas': 0,
            'missing_deltas': 0,
            'counter_resets': _counter_bucket(),
            'counter_rollovers': _counter_bucket(),
            'invalid_values': _counter_bucket(),
        }
        for c in cfg['counters']
    }

    series_seen = set()
    prev_state = {}
    emitted_intervals = 0
    max_examples = cfg['max_examples']

    with _atomic_csv(safe_table_output) as writer:
        writer.writerow(cfg['output_columns'])
        with localcontext() as ctx:
            ctx.prec = 64
            for rowno, row in selection.rows(required_columns):
                entity = [_cell(row[col], col) for col in cfg['series_columns']]
                if any(v is None or (isinstance(v, str) and not known_identity(v)) for v in entity):
                    raise ValueError(
                        f'Unknown or blank series identity at row {rowno}. '
                        f'Resolve series segmentation before differencing.'
                    )
                s_key = _series_key(entity)
                s_dict = dict(zip(cfg['series_columns'], entity))
                series_seen.add(s_key)

                raw_t = row[cfg['time_column']]
                t_dec = _parse_decimal(raw_t)
                if t_dec is None:
                    _record_example(
                        diagnostics['invalid_values'],
                        {
                            'source_row': rowno,
                            'series': s_dict,
                            'column': cfg['time_column'],
                            'raw_value': _preview_raw(raw_t),
                            'reason': 'missing_or_invalid_time',
                        },
                        max_examples,
                    )
                    prev_state[s_key] = None
                    continue

                t_s = t_dec * cfg['time_scale'] - cfg['time_origin']
                if not math.isfinite(float(t_s)):
                    raise ValueError(f'Scaled time overflow at row {rowno}')

                curr_vals = []
                for spec in cfg['counters']:
                    raw_c = row[spec['column']]
                    val_dec, err_reason = _parse_counter_value(raw_c, spec)
                    if err_reason is not None:
                        example = {
                            'source_row': rowno,
                            'series': s_dict,
                            'counter': spec['output_column'],
                            'column': spec['column'],
                            'raw_value': _preview_raw(raw_c),
                            'reason': err_reason,
                        }
                        _record_example(diagnostics['invalid_values'], example, max_examples)
                        _record_example(per_counter[spec['output_column']]['invalid_values'], example, max_examples)
                    curr_vals.append(val_dec)

                prev = prev_state.get(s_key)
                if prev is None:
                    prev_state[s_key] = (rowno, t_s, curr_vals)
                    continue

                prev_rowno, prev_t_s, prev_vals = prev
                dt_s = t_s - prev_t_s
                if dt_s <= 0:
                    _record_example(
                        diagnostics['time_reversals'],
                        {
                            'source_rows': [prev_rowno, rowno],
                            'series': s_dict,
                            'prev_time_s': _json_decimal(prev_t_s),
                            'curr_time_s': _json_decimal(t_s),
                            'dt_s': _json_decimal(dt_s),
                            'kind': 'duplicate_time' if dt_s == 0 else 'time_reversal',
                        },
                        max_examples,
                    )
                    prev_state[s_key] = (rowno, t_s, curr_vals)
                    continue

                if dt_s > cfg['max_gap_s']:
                    _record_example(
                        diagnostics['time_gaps'],
                        {
                            'source_rows': [prev_rowno, rowno],
                            'series': s_dict,
                            'prev_time_s': _json_decimal(prev_t_s),
                            'curr_time_s': _json_decimal(t_s),
                            'dt_s': _json_decimal(dt_s),
                            'max_gap_s': _json_decimal(cfg['max_gap_s']),
                        },
                        max_examples,
                    )
                    prev_state[s_key] = (rowno, t_s, curr_vals)
                    continue

                delta_cells = []
                for spec, prev_v, curr_v in zip(cfg['counters'], prev_vals, curr_vals):
                    out_col = spec['output_column']
                    pc = per_counter[out_col]
                    if prev_v is None or curr_v is None:
                        delta_cells.append('')
                        pc['missing_deltas'] += 1
                    elif curr_v >= prev_v:
                        delta = curr_v - prev_v
                        delta_cells.append(_format_decimal(delta))
                        pc['valid_deltas'] += 1
                    elif spec['rollover_policy'] == 'mark_missing':
                        delta_cells.append('')
                        pc['missing_deltas'] += 1
                        example = {
                            'source_rows': [prev_rowno, rowno],
                            'series': s_dict,
                            'counter': out_col,
                            'column': spec['column'],
                            'prev_value': _json_decimal(prev_v),
                            'curr_value': _json_decimal(curr_v),
                            'reason': 'counter_decrease_mark_missing',
                        }
                        _record_example(diagnostics['counter_resets'], example, max_examples)
                        _record_example(pc['counter_resets'], example, max_examples)
                    else:
                        wrapped = (spec['modulus'] - prev_v) + curr_v
                        if spec['max_wrap_delta'] is not None and wrapped > spec['max_wrap_delta']:
                            delta_cells.append('')
                            pc['missing_deltas'] += 1
                            example = {
                                'source_rows': [prev_rowno, rowno],
                                'series': s_dict,
                                'counter': out_col,
                                'column': spec['column'],
                                'bit_width': spec['bit_width'],
                                'prev_value': _json_decimal(prev_v),
                                'curr_value': _json_decimal(curr_v),
                                'wrapped_delta': _json_decimal(wrapped),
                                'max_wrap_delta': _json_decimal(spec['max_wrap_delta']),
                                'reason': 'wrapped_delta_exceeds_max_wrap_delta',
                            }
                            _record_example(diagnostics['counter_resets'], example, max_examples)
                            _record_example(pc['counter_resets'], example, max_examples)
                        else:
                            delta_cells.append(_format_decimal(wrapped))
                            pc['valid_deltas'] += 1
                            example = {
                                'source_rows': [prev_rowno, rowno],
                                'series': s_dict,
                                'counter': out_col,
                                'column': spec['column'],
                                'bit_width': spec['bit_width'],
                                'prev_value': _json_decimal(prev_v),
                                'curr_value': _json_decimal(curr_v),
                                'wrapped_delta': _json_decimal(wrapped),
                            }
                            _record_example(diagnostics['counter_rollovers'], example, max_examples)
                            _record_example(pc['counter_rollovers'], example, max_examples)

                carry_cells = []
                for col in cfg['carry_columns']:
                    val = _cell(row[col], col)
                    carry_cells.append('' if val is None else str(val))

                writer.writerow(
                    [str(v) for v in entity]
                    + [
                        _format_decimal(prev_t_s),
                        _format_decimal(t_s),
                        _format_decimal(dt_s),
                        str(prev_rowno),
                        str(rowno),
                    ]
                    + delta_cells
                    + carry_cells
                )
                emitted_intervals += 1
                prev_state[s_key] = (rowno, t_s, curr_vals)

        if sha256(source_path) != before:
            raise ValueError('Source table changed during counter differencing: ' + str(source_path))
        if profile_artifacts:
            check_artifacts(profile_artifacts)
        if extra_checksums:
            for check_path, expected_hash in extra_checksums.items():
                if not Path(check_path).is_file() or sha256(check_path) != expected_hash:
                    raise ValueError('Input artifact changed during counter differencing: ' + str(check_path))

    table_digest = sha256(safe_table_output)
    return {
        'schema_version': 1,
        'configuration': request,
        'source': {
            'path': str(source_path),
            'sha256': before,
            'scanned_rows': selection.scanned,
            'selected_rows': selection.selected,
            **selection.provenance,
        },
        'table_output': {
            'path': str(safe_table_output),
            'sha256': table_digest,
            'columns': cfg['output_columns'],
            'rows': emitted_intervals,
        },
        'n_series': len(series_seen),
        'emitted_intervals': emitted_intervals,
        'diagnostics': diagnostics,
        'per_counter': per_counter,
        'inputs_unchanged': True,
        'scope': [
            'Interval deltas are emitted only for consecutive valid observations within the same declared series with 0 < dt_s <= max_gap_s.',
            'No deltas are interpolated or fabricated across time gaps, time reversals or duplicate timestamps, missing timestamps, invalid values, or counter decreases under mark_missing.',
            'When a time reversal occurs within a series, no delta is emitted across the reversal; subsequent increasing observations resume from the post-reversal row and may require explicit run segmentation before windowing.',
            'Under wrap_unsigned, a single modulo wrap is applied only when 0 <= curr < prev < 2**bit_width (and within max_wrap_delta if configured); multiple wraps within one interval cannot be detected from counter readings alone.',
            'carry_columns record end-row values and do not prove constancy across the interval.',
            'Diagnostic example lists are bounded by max_examples; reported counts are exact totals over all selected rows.',
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', required=True)
    parser.add_argument('--table-output', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()

    request_path = canonical_path(args.request)
    request, request_digest = snapshot_json(request_path)
    tool_files = [
        Path(__file__),
        *(Path(__file__).with_name(name) for name in ('common.py', 'field_semantics.py', 'investigation_io.py')),
    ]
    pre_inputs = [request_path, *tool_files]
    if isinstance(request, dict) and isinstance(request.get('source'), dict) and isinstance(request['source'].get('path'), str):
        path_base = request.get('path_base', 'request_dir')
        if path_base in {'request_dir', 'cwd'} and request['source']['path'].strip():
            pre_inputs.append(resolve_configured_path(request['source']['path'], request_dir=request_path.parent, path_base=path_base))
    ensure_output_safe(args.table_output, pre_inputs, '.csv')
    ensure_output_safe(args.output, pre_inputs + [args.table_output], '.json')

    result = diff_counters(
        request,
        args.table_output,
        base=request_path.parent,
        protected_inputs=[request_path, *tool_files],
        extra_checksums={request_path: request_digest},
        audit_output=args.output,
    )
    sources = [Path(p) for p in source_paths(result)]
    result['provenance'] = provenance(request_path, sources, tool_files)

    src = result['source']
    profile = src.get('field_profile')
    artifacts = [src] + ([profile, *profile['reference_artifacts']] if profile else [])
    if sha256(request_path) != request_digest or any(sha256(a['path']) != a['sha256'] for a in artifacts):
        raise ValueError('Input changed during counter differencing; refusing to publish stale audit')
    write_json(args.output, result, [request_path, *sources, *tool_files, Path(result['table_output']['path'])])


if __name__ == '__main__':
    main()
