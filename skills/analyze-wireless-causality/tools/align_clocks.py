"""Apply an explicitly reviewed linear clock transform with outward-rounded uncertainty bounds."""
import argparse
import contextlib
import csv
import math
import tempfile
from decimal import Decimal, DecimalException, Inexact, InvalidOperation, localcontext
from pathlib import Path

from common import (canonical_path, ensure_output_safe, finite_number, known_identity,
                    require_keys, resolve_configured_path, sha256, table_rows, write_json)
from field_semantics import text
from investigation_io import provenance, snapshot_json


ADDED_COLUMNS = ('source_row', 'target_clock_id', 'aligned_time_s', 'aligned_time_lo_s', 'aligned_time_hi_s')
PPM = Decimal('1e-6')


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


def _endpoint(value, direction):
    # Match control_log._endpoint: downstream Decimal(str(float)) must never narrow the bound.
    numeric = finite_number(value, 'aligned time in seconds')
    while (Decimal(str(numeric)) - value) * direction < 0:
        numeric = math.nextafter(numeric, direction * math.inf)
        numeric = finite_number(numeric, 'aligned time in seconds')
    return 0.0 if numeric == 0.0 else numeric


def _identity_text(value, label):
    if not known_identity(value) or value != value.strip():
        raise ValueError('Supply an explicit non-placeholder ' + label)
    return text(value, label)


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


def _validate_request(request):
    required = {'schema_version', 'source', 'time_column', 'source_time_scale', 'transform'}
    require_keys(request, required, required | {'path_base', 'max_examples'}, 'clock alignment request')
    if type(request['schema_version']) is not int or request['schema_version'] != 1:
        raise ValueError('Expected schema_version 1')
    path_base = request.get('path_base', 'request_dir')
    if path_base not in {'request_dir', 'cwd'}:
        raise ValueError("path_base must be 'request_dir' or 'cwd'")
    max_examples = request.get('max_examples', 20)
    if type(max_examples) is not int or max_examples < 1:
        raise ValueError('max_examples must be a positive integer')

    source = request['source']
    require_keys(source, {'path'}, {'path', 'sheet', 'header_row', 'encoding'}, 'source')
    text(source['path'], 'source path')

    time_column = text(request['time_column'], 'time_column')
    if time_column != time_column.strip():
        raise ValueError('time_column must be an exact stripped column name')
    source_time_scale = Decimal(str(finite_number(request['source_time_scale'], 'source_time_scale', positive=True)))

    transform = request['transform']
    t_required = {'source_clock_id', 'target_clock_id', 'offset_s', 'base_uncertainty_s', 'anchor_evidence'}
    t_allowed = t_required | {'scale', 'drift_ppm', 't_ref_s', 'drift_uncertainty_ppm'}
    require_keys(transform, t_required, t_allowed, 'transform')

    source_clock_id = _identity_text(transform['source_clock_id'], 'source_clock_id')
    target_clock_id = _identity_text(transform['target_clock_id'], 'target_clock_id')
    anchor_evidence = _identity_text(transform['anchor_evidence'], 'anchor_evidence')

    offset_s = Decimal(str(finite_number(transform['offset_s'], 'offset_s')))
    t_ref_s = Decimal(str(finite_number(transform.get('t_ref_s', 0), 't_ref_s')))

    if 'scale' in transform and 'drift_ppm' in transform:
        raise ValueError('Specify either transform.scale or transform.drift_ppm, not both')
    try:
        with localcontext() as ctx:
            ctx.prec = 100
            ctx.traps[Inexact] = True
            if 'scale' in transform:
                scale = Decimal(str(finite_number(transform['scale'], 'scale', positive=True)))
                drift_ppm = (scale - Decimal(1)) * Decimal('1e6')
            elif 'drift_ppm' in transform:
                drift_ppm = Decimal(str(finite_number(transform['drift_ppm'], 'drift_ppm')))
                scale = Decimal(1) + drift_ppm * PPM
                if scale <= 0:
                    raise ValueError('drift_ppm produces a nonpositive clock scale')
            else:
                scale = Decimal(1)
                drift_ppm = Decimal(0)
    except DecimalException as exc:
        raise ValueError(f'Clock transform parameters exceed exact Decimal precision: {exc}') from exc

    base_uncertainty_s = Decimal(str(finite_number(transform['base_uncertainty_s'], 'base_uncertainty_s')))
    if base_uncertainty_s < 0:
        raise ValueError('base_uncertainty_s must be nonnegative')
    drift_uncertainty_ppm = Decimal(
        str(finite_number(transform.get('drift_uncertainty_ppm', 0), 'drift_uncertainty_ppm'))
    )
    if drift_uncertainty_ppm < 0:
        raise ValueError('drift_uncertainty_ppm must be nonnegative')

    return {
        'path_base': path_base,
        'max_examples': max_examples,
        'source': source,
        'time_column': time_column,
        'source_time_scale': source_time_scale,
        'source_clock_id': source_clock_id,
        'target_clock_id': target_clock_id,
        'anchor_evidence': anchor_evidence,
        'offset_s': offset_s,
        't_ref_s': t_ref_s,
        'scale': scale,
        'drift_ppm': drift_ppm,
        'base_uncertainty_s': base_uncertainty_s,
        'drift_uncertainty_ppm': drift_uncertainty_ppm,
    }


def align_clocks(request, table_output, *, base=None, protected_inputs=(), extra_checksums=None):
    """Apply an explicit linear clock transform to a table and emit an audited UTF-8 CSV."""
    cfg = _validate_request(request)
    source_path = resolve_configured_path(cfg['source']['path'], request_dir=base, path_base=cfg['path_base'])
    safe_table_output = ensure_output_safe(table_output, [*protected_inputs, source_path], '.csv')
    before = sha256(source_path)

    original_columns = []
    output_columns = []
    scanned_rows = 0
    valid_time_rows = 0
    invalid_time_rows = {'count': 0, 'examples': []}
    min_u_exact = max_u_exact = None
    max_rounded_half_width = None
    min_lo_f = max_hi_f = None

    with _atomic_csv(safe_table_output) as writer:
        def on_header(names):
            collisions = sorted(set(names) & set(ADDED_COLUMNS))
            if collisions:
                raise ValueError('Output alignment columns collide with existing input columns: ' + ', '.join(collisions))
            original_columns.extend(names)
            output_columns.extend(list(names) + list(ADDED_COLUMNS))
            writer.writerow(output_columns)

        with localcontext() as ctx:
            ctx.prec = 100
            ctx.traps[Inexact] = True
            for rowno, row in table_rows(
                source_path,
                sheet=cfg['source'].get('sheet'),
                header_row=cfg['source'].get('header_row', 1),
                required_columns=(cfg['time_column'],),
                on_header=on_header,
                encoding=cfg['source'].get('encoding', 'utf-8-sig'),
            ):
                scanned_rows += 1
                orig_cells = ['' if row[col] is None else str(row[col]) for col in original_columns]
                raw_t = row[cfg['time_column']]
                raw_dec = _parse_decimal(raw_t)
                if raw_dec is None:
                    invalid_time_rows['count'] += 1
                    if len(invalid_time_rows['examples']) < cfg['max_examples']:
                        invalid_time_rows['examples'].append({
                            'source_row': rowno,
                            'raw_value': None if raw_t is None else str(raw_t),
                        })
                    writer.writerow(orig_cells + [str(rowno), cfg['target_clock_id'], '', '', ''])
                    continue

                try:
                    t_src = raw_dec * cfg['source_time_scale']
                    delta_ref = t_src - cfg['t_ref_s']
                    t_aligned = cfg['offset_s'] + cfg['scale'] * delta_ref
                    half_width = cfg['base_uncertainty_s'] + abs(delta_ref) * cfg['drift_uncertainty_ppm'] * PPM
                    lo_exact = t_aligned - half_width
                    hi_exact = t_aligned + half_width
                except DecimalException as exc:
                    raise ValueError(
                        f'Clock alignment arithmetic at source row {rowno} exceeded exact Decimal precision: {exc}'
                    ) from exc

                finite_number(t_aligned, f'aligned time at row {rowno}')
                lo_f = _endpoint(lo_exact, -1)
                hi_f = _endpoint(hi_exact, 1)
                rounded_half = (Decimal(str(hi_f)) - Decimal(str(lo_f))) * Decimal('0.5')

                valid_time_rows += 1
                min_u_exact = half_width if min_u_exact is None else min(min_u_exact, half_width)
                max_u_exact = half_width if max_u_exact is None else max(max_u_exact, half_width)
                max_rounded_half_width = (
                    rounded_half if max_rounded_half_width is None else max(max_rounded_half_width, rounded_half)
                )
                min_lo_f = lo_f if min_lo_f is None else min(min_lo_f, lo_f)
                max_hi_f = hi_f if max_hi_f is None else max(max_hi_f, hi_f)

                writer.writerow(orig_cells + [
                    str(rowno),
                    cfg['target_clock_id'],
                    _format_decimal(t_aligned),
                    str(lo_f),
                    str(hi_f),
                ])

        if sha256(source_path) != before:
            raise ValueError('Source table changed during clock alignment: ' + str(source_path))
        if extra_checksums:
            for check_path, expected_hash in extra_checksums.items():
                if not Path(check_path).is_file() or sha256(check_path) != expected_hash:
                    raise ValueError('Input artifact changed during clock alignment: ' + str(check_path))

    table_digest = sha256(safe_table_output)
    return {
        'schema_version': 1,
        'configuration': request,
        'source': {
            'path': str(source_path),
            'sha256': before,
            'sheet': cfg['source'].get('sheet'),
            'header_row': cfg['source'].get('header_row', 1),
            'encoding': cfg['source'].get('encoding', 'utf-8-sig'),
            'scanned_rows': scanned_rows,
            'valid_time_rows': valid_time_rows,
        },
        'table_output': {
            'path': str(safe_table_output),
            'sha256': table_digest,
            'columns': output_columns,
            'rows': scanned_rows,
        },
        'transform': {
            'source_clock_id': cfg['source_clock_id'],
            'target_clock_id': cfg['target_clock_id'],
            'time_column': cfg['time_column'],
            'source_time_scale': finite_number(cfg['source_time_scale'], 'source_time_scale'),
            'offset_s': finite_number(cfg['offset_s'], 'offset_s'),
            'scale': finite_number(cfg['scale'], 'scale'),
            'drift_ppm': finite_number(cfg['drift_ppm'], 'drift_ppm'),
            't_ref_s': finite_number(cfg['t_ref_s'], 't_ref_s'),
            'base_uncertainty_s': finite_number(cfg['base_uncertainty_s'], 'base_uncertainty_s'),
            'drift_uncertainty_ppm': finite_number(cfg['drift_uncertainty_ppm'], 'drift_uncertainty_ppm'),
            'anchor_evidence': cfg['anchor_evidence'],
            'formula': 't_aligned = offset_s + scale * (t_source_s - t_ref_s)',
            'uncertainty_formula': 'u(t_source_s) = base_uncertainty_s + abs(t_source_s - t_ref_s) * drift_uncertainty_ppm * 1e-6',
        },
        'uncertainty_summary_s': {
            'min_half_width_s': None if min_u_exact is None else _endpoint(min_u_exact, -1),
            'max_half_width_s': None if max_u_exact is None else _endpoint(max_u_exact, 1),
            'max_outward_rounded_half_width_s': (
                None if max_rounded_half_width is None else _endpoint(max_rounded_half_width, 1)
            ),
        },
        'aligned_time_range_s': {
            'min_lo_s': min_lo_f,
            'max_hi_s': max_hi_f,
        },
        'invalid_time_rows': invalid_time_rows,
        'inputs_unchanged': True,
        'scope': [
            'Applies only the explicitly declared linear clock transform and uncertainty model; offsets and drift are never estimated or fitted from data.',
            'Lower and upper bounds [aligned_time_lo_s, aligned_time_hi_s] are computed in exact Decimal arithmetic and rounded outward to IEEE-754 float64 so downstream consumers never narrow declared uncertainty.',
            'Rows with missing or invalid source timestamps are retained in the output table with empty aligned time cells and recorded in invalid_time_rows.',
            'Unmodeled clock steps, NTP slews, sleep discontinuities, or nonlinear oscillator drift are not detected or corrected.',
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

    result = align_clocks(
        request,
        args.table_output,
        base=request_path.parent,
        protected_inputs=[request_path, *tool_files],
        extra_checksums={request_path: request_digest},
    )
    src_path = Path(result['source']['path'])
    result['provenance'] = provenance(request_path, [src_path], tool_files)

    if sha256(request_path) != request_digest or sha256(src_path) != result['source']['sha256']:
        raise ValueError('Input changed during clock alignment; refusing to publish stale audit')
    write_json(args.output, result, [request_path, src_path, *tool_files, Path(result['table_output']['path'])])


if __name__ == '__main__':
    main()
