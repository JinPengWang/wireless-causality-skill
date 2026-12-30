"""Shared validated I/O, measurement identities and normalized-window checks."""
import csv
import ctypes
import hashlib
import json
import math
import os
import tempfile
from pathlib import Path


def _windows_long_path(text):
    if os.name != 'nt':
        return text
    buf = ctypes.create_unicode_buffer(32768)
    get_long = ctypes.windll.kernel32.GetLongPathNameW
    length = get_long(text, buf, len(buf))
    if 0 < length < len(buf):
        return buf.value
    return text


def canonical_path(path, *, follow_symlinks=True):
    """Normalize paths consistently across OSes, eliminating Windows 8.3 short-path drift."""
    p = Path(path)
    if follow_symlinks:
        return p.resolve()
    absolute = Path(os.path.abspath(p)) if os.name == 'nt' else p.absolute()
    if os.name != 'nt':
        return absolute
    # Expand any 8.3 short components on the deepest existing ancestor without resolving symlinks.
    probe = absolute
    tail = []
    while not probe.exists() and probe.parent != probe:
        tail.append(probe.name)
        probe = probe.parent
    expanded = Path(_windows_long_path(str(probe))) if probe.exists() else probe
    for part in reversed(tail):
        expanded = expanded / part
    return expanded


def resolve_configured_path(raw_path, *, request_dir=None, path_base='cwd'):
    """Resolve a path from a request according to an explicit path_base ('cwd' or 'request_dir')."""
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ValueError('Path must be a nonempty string')
    if path_base not in {'cwd', 'request_dir'}:
        raise ValueError("path_base must be 'cwd' or 'request_dir'")
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return canonical_path(candidate)
    base = Path.cwd() if path_base == 'cwd' or request_dir is None else Path(request_dir)
    return canonical_path(base / candidate)


def compress_row_ranges(rows):
    """Losslessly compress sorted positive integers into closed [start, end] ranges or scalars."""
    if not rows:
        return []
    ordered = sorted(rows)
    out = []
    start = prev = ordered[0]
    for value in ordered[1:]:
        if value == prev:
            continue
        if value == prev + 1:
            prev = value
        else:
            out.append(start if start == prev else [start, prev])
            start = prev = value
    out.append(start if start == prev else [start, prev])
    return out


def expand_row_ranges(spec):
    """Expand either a plain integer list or compressed [start, end] range entries."""
    if not isinstance(spec, list):
        raise ValueError('Row list must be a JSON array')
    out = []
    for item in spec:
        if type(item) is int:
            out.append(item)
        elif (isinstance(item, list) and len(item) == 2
              and type(item[0]) is int and type(item[1]) is int and item[0] <= item[1]):
            out.extend(range(item[0], item[1] + 1))
        else:
            raise ValueError('Invalid source_rows entry: expected integer or [start, end]')
    return out


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def parse_json(text):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('Duplicate JSON key: ' + key)
            result[key] = value
        return result
    def invalid(value):
        raise ValueError('Non-finite JSON constant: ' + value)
    return json.loads(text,
                      object_pairs_hook=pairs, parse_constant=invalid,
                      parse_float=lambda value: finite_number(value, 'JSON number'))


def read_json(path):
    return parse_json(Path(path).read_text(encoding='utf-8-sig'))


def ensure_output_safe(path, inputs=(), suffix=None):
    output = canonical_path(path)
    if suffix and output.suffix.lower() != suffix:
        raise ValueError('Output must use ' + suffix)
    if output.is_dir():
        raise ValueError('Output is a directory')
    for source in inputs:
        source = canonical_path(source)
        if output == source or (output.exists() and source.exists() and os.path.samefile(output, source)):
            raise ValueError('Output must not overwrite an input or evidence artifact: ' + str(source))
    return output


def source_paths(payload):
    paths = []
    for source in [*payload.get('sources', []), payload.get('source')]:
        if not isinstance(source, dict):
            continue
        if 'path' in source:
            paths.append(str(canonical_path(source['path'])))
        profile = source.get('field_profile')
        if isinstance(profile, dict):
            paths.extend(str(canonical_path(item['path'])) for item in [profile, *profile.get('reference_artifacts', [])]
                         if isinstance(item, dict) and 'path' in item)
    paths.extend(str(canonical_path(w['source_path'])) for w in payload.get('windows', []) if w.get('source_path'))
    return sorted(set(paths))


def atomic_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n',
                                         dir=path.parent, prefix='write_', suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(text)
        temporary.replace(path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def write_json(path, value, inputs=(), *, compact=False):
    output = ensure_output_safe(path, inputs, '.json')
    if compact:
        text = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n'
    else:
        text = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    atomic_text(output, text)


def number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError, OverflowError):
        return None


def finite_number(value, label, positive=False):
    n = number(value)
    if n is None or (positive and n <= 0):
        raise ValueError(label + ' must be finite' + (' and positive' if positive else ''))
    return n


def grid_position(time_s, width):
    """Snap decimal time boundaries consistently before flooring or ceiling."""
    position = time_s / width
    if not math.isfinite(position):
        raise ValueError('Grid position is not finite; check time units')
    nearest = round(position)
    return float(nearest) if abs(position - nearest) <= max(1e-12, 8 * math.ulp(position)) else position


def same_time(left, right, arithmetic_scale=0.):
    """Allow rounding at the represented scale, without a fixed gap in seconds."""
    tolerance = 4 * max(math.ulp(left), math.ulp(right), math.ulp(arithmetic_scale))
    return math.isclose(left, right, rel_tol=0., abs_tol=tolerance)


def require_keys(obj, required, allowed, context):
    if not isinstance(obj, dict):
        raise ValueError(context + ' must be an object')
    missing, unknown = set(required) - obj.keys(), obj.keys() - set(allowed)
    if missing or unknown:
        raise ValueError(f'{context}: missing={sorted(missing)} unknown={sorted(unknown)}')


def known_identity(value):
    return isinstance(value, str) and value.strip().casefold() not in {
        '', 'unknown', 'unpaired', 'unavailable', 'unspecified', 'none', 'null', 'n/a', 'na'}


def measurement_signature(row):
    kind = row.get('kind', 'external_interval_mean')
    if kind not in {'external_interval_mean','interval_mean','interval_amount','ratio','event_mean','event_fraction','event_sum','event_count'}:
        raise ValueError('Unknown measurement aggregation kind')
    definition = row.get('definition')
    identity = row.get('measurement_id')
    if identity is not None and (not isinstance(identity, str) or not known_identity(identity) or identity.strip().startswith(('REPLACE_', 'TODO'))):
        raise ValueError('measurement_id must be a nonempty string')
    if not isinstance(definition, str) or not definition.strip():
        raise ValueError('A normalized metric requires a measurement definition')
    families = {'interval_mean': 'duration_mean', 'external_interval_mean': 'duration_mean',
                'interval_amount': 'exposure_rate', 'event_sum': 'exposure_rate', 'event_count': 'exposure_rate',
                'ratio': 'pooled_observation_mean', 'event_mean': 'pooled_observation_mean',
                'event_fraction': 'pooled_observation_mean'}
    return (families[kind] if identity else kind, row['unit'], identity.strip() if identity else definition.strip())


def select_windows(windows, metric=None, direction=None, run_ids=None):
    """Select exact reviewed identities; fail on a missing requested recording."""
    if run_ids is not None:
        if (not isinstance(run_ids, list) or not run_ids
                or any(not known_identity(run_id) for run_id in run_ids)
                or len(set(run_ids)) != len(run_ids)):
            raise ValueError('run_ids must be a nonempty list of distinct recording identities')
    wanted = set(run_ids or ())
    selected = [r for r in windows if (metric is None or r['metric'] == metric)
                and (direction is None or r['direction'] == direction)
                and (not wanted or r['run_id'] in wanted)]
    missing = wanted - {r['run_id'] for r in selected}
    if missing:
        raise ValueError('No selected metric/direction windows for recordings: ' + ', '.join(sorted(missing)))
    if not selected:
        raise ValueError('No windows match the requested selection')
    return selected


def validate_windows(windows):
    """Validate adapter outputs before statistics; return normalized copies."""
    if not isinstance(windows, list) or not windows:
        raise ValueError('Provide a nonempty list of normalized windows')
    required = {'run_id', 'entity', 'direction', 'condition', 'pair_id', 'metric', 'unit',
                'start_s', 'end_s', 'coverage', 'value'}
    result = []
    metadata = {}
    series = {}
    for original in windows:
        if not isinstance(original, dict) or not required <= original.keys():
            raise ValueError('Incomplete normalized window')
        row = dict(original)
        for key in required - {'start_s', 'end_s', 'coverage', 'value'}:
            if not isinstance(row[key], str) or not row[key].strip():
                raise ValueError('Nonempty string required: ' + key)
        for key in ['start_s', 'end_s', 'coverage']:
            row[key] = finite_number(row[key], key)
        if row['end_s'] <= row['start_s'] or not 0 <= row['coverage'] <= 1 + 1e-8:
            raise ValueError('Invalid window duration or coverage')
        row['coverage'] = min(row['coverage'], 1.)
        if math.isclose(row['coverage'], 1., rel_tol=1e-9, abs_tol=1e-12):
            row['coverage'] = 1.
        if row['value'] is not None:
            row['value'] = finite_number(row['value'], 'window value')
            if row['coverage'] == 0:
                raise ValueError('A measured value needs positive observation coverage')
        signature = measurement_signature(row)
        for key in ['aggregation_numerator', 'aggregation_denominator', 'scale']:
            if key in row:
                row[key] = finite_number(row[key], key)
        if row.get('kind') in {'ratio', 'event_mean', 'event_fraction'} and not {'aggregation_numerator', 'aggregation_denominator', 'scale'} <= row.keys():
            raise ValueError('Count/observation measurements require aggregation primitives')
        if row.get('kind') in {'ratio', 'event_fraction'} and (row['scale'] <= 0 or not 0 <= row['aggregation_numerator'] <= row['aggregation_denominator']):
            raise ValueError('Invalid normalized fraction primitives')
        if row.get('kind') == 'event_count' and row.get('aggregation_numerator', 0) < 0:
            raise ValueError('Negative event count')
        if row.get('aggregation_denominator', 0) < 0:
            raise ValueError('Negative aggregation denominator')
        if 'aggregation_denominator' in row and row['value'] is not None:
            if not {'aggregation_numerator', 'scale'} <= row.keys() or row['aggregation_denominator'] <= 0:
                raise ValueError('Incomplete aggregation primitives')
            expected = row['aggregation_numerator'] / row['aggregation_denominator'] * row['scale']
            if not math.isclose(row['value'], expected, rel_tol=1e-8, abs_tol=1e-10):
                raise ValueError('Value disagrees with retained aggregation primitives')
        meta = tuple(row[k] for k in ['entity', 'direction', 'condition', 'pair_id'])
        if row['run_id'] in metadata and metadata[row['run_id']] != meta:
            raise ValueError('Conflicting metadata within a run')
        metadata[row['run_id']] = meta
        key = (row['run_id'], row['metric'])
        if key in series and series[key][0] != signature:
            raise ValueError('Conflicting measurement definitions within a run/metric')
        series.setdefault(key, (signature, []))[1].append(row)
        result.append(row)
    for _, rows in series.values():
        rows.sort(key=lambda r: r['start_s'])
        if any(b['start_s'] < a['end_s'] and not same_time(b['start_s'], a['end_s'])
               for a, b in zip(rows, rows[1:])):
            raise ValueError('Overlapping normalized windows')
    return result


def table_rows(path, sheet=None, header_row=1, required_columns=(), *, on_header=None, encoding='utf-8-sig'):
    """Yield source row and stripped, unique headers; check headers before filtering."""
    if type(header_row) is not int or header_row < 1:
        raise ValueError('header_row must be a positive integer')
    if not isinstance(encoding, str) or not encoding.strip():
        raise ValueError('encoding must be a nonempty string')
    path = Path(path)
    def checked(headers):
        names = [str(h).strip() if h is not None else '' for h in headers]
        if not names or not all(names) or len(set(names)) != len(names):
            raise ValueError('Blank or duplicate headers: provide a reviewed header mapping')
        missing = set(required_columns) - set(names)
        if missing:
            raise ValueError('Mapped column is absent: ' + ', '.join(sorted(missing)))
        if on_header is not None:
            on_header(tuple(names))
        return names
    suffix = path.suffix.lower()
    if suffix == '.xlsx':
        import openpyxl
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            if sheet is None and len(workbook.sheetnames) != 1:
                raise ValueError('Select an explicit sheet for a multi-sheet workbook')
            if sheet is not None and sheet not in workbook.sheetnames:
                raise ValueError('Selected sheet is absent')
            ws = workbook[sheet] if sheet is not None else workbook[workbook.sheetnames[0]]
            # Exporters can understate either dimension. Stream the actual cells to
            # EOF without an initial full-sheet pass (including for sampled audits).
            ws.reset_dimensions()
            rows = ws.iter_rows(min_row=header_row, values_only=True)
            header = list(next(rows, ()))
            # Formatting can extend a header row far past the final named field.
            # A subsequent populated cell beyond that field still fails below.
            while header and header[-1] is None:
                header.pop()
            names = checked(header)
            for rowno, row in enumerate(rows, header_row + 1):
                if any(v is not None for v in row):
                    if len(row) > len(names) and any(v is not None for v in row[len(names):]):
                        raise ValueError(f'Blank or duplicate headers: data extends beyond the header at row {rowno}')
                    if len(row) < len(names):
                        row += (None,) * (len(names) - len(row))
                    yield rowno, dict(zip(names, row))
        finally:
            workbook.close()
    elif suffix in {'.csv', '.tsv'}:
        if sheet is not None:
            raise ValueError('Remove sheet for CSV/TSV sources. Only XLSX supports worksheet selection.')
        delimiter = '\t' if suffix == '.tsv' else ','
        try:
            with path.open(encoding=encoding, newline='') as stream:
                rows = csv.reader(stream, delimiter=delimiter, strict=True)
                rowno = 1
                try:
                    for rowno in range(1, header_row):
                        next(rows, None)
                    rowno = header_row
                    names = checked(next(rows, ()))
                    rowno += 1
                    for row in rows:
                        if row:
                            if len(row) != len(names):
                                raise ValueError(f'Column count mismatch at row {rowno}')
                            yield rowno, dict(zip(names, row))
                        rowno += 1
                except csv.Error as exc:
                    format_name = suffix[1:].upper()
                    raise ValueError(f'Malformed {format_name} {path.name} at record {rowno} '
                                     f'(through physical line {rows.line_num}): {exc}') from exc
        except UnicodeDecodeError as exc:
            raise ValueError(f'Could not decode {path.name} with encoding {encoding!r}: {exc}. '
                             f'Specify an explicit source.encoding (e.g. "gb18030" or "utf-8").') from exc
    elif suffix in {'.jsonl', '.ndjson'}:
        if sheet is not None:
            raise ValueError('Remove sheet for JSONL/NDJSON sources. Only XLSX supports worksheet selection.')
        if header_row != 1:
            raise ValueError('header_row must be 1 for JSONL/NDJSON object streams')
        names = None
        raw_keys = None
        try:
            with path.open(encoding=encoding) as stream:
                for lineno, line in enumerate(stream, 1):
                    text = line.strip()
                    if not text:
                        continue
                    record = parse_json(text)
                    if not isinstance(record, dict):
                        raise ValueError(f'JSONL line {lineno} must be a JSON object')
                    if names is None:
                        raw_keys = list(record.keys())
                        names = checked(raw_keys)
                        expected = set(raw_keys)
                    elif set(record.keys()) != expected:
                        raise ValueError(f'JSONL schema mismatch at line {lineno}: keys differ from initial record')
                    yield lineno, {clean: record[raw] for raw, clean in zip(raw_keys, names)}
        except UnicodeDecodeError as exc:
            raise ValueError(f'Could not decode {path.name} with encoding {encoding!r}: {exc}.') from exc
        if names is None:
            raise ValueError('Blank or duplicate headers: JSONL file has no records')
    elif suffix == '.parquet':
        if sheet is not None:
            raise ValueError('Remove sheet for Parquet sources. Only XLSX supports worksheet selection.')
        if header_row != 1:
            raise ValueError('header_row must be 1 for Parquet sources')
        try:
            import pyarrow.parquet as pq
        except ImportError as exc:
            raise ImportError('Reading .parquet tables requires the optional pyarrow package') from exc
        parquet_file = pq.ParquetFile(path)
        raw_keys = list(parquet_file.schema_arrow.names)
        names = checked(raw_keys)
        rowno = 1
        for batch in parquet_file.iter_batches(batch_size=8192):
            columns = batch.to_pydict()
            n_rows = batch.num_rows
            for i in range(n_rows):
                yield rowno, {clean: columns[raw][i] for raw, clean in zip(raw_keys, names)}
                rowno += 1
    else:
        raise ValueError('Supported tables: .xlsx, .csv, .tsv, .jsonl, .ndjson, .parquet; add a tested reader for other formats')
