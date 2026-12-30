"""Stream semi-structured text logs into audited, line-numbered CSV tables via explicit regex rules."""
import argparse
import codecs
import contextlib
import csv
import math
import re
import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path

from common import (canonical_path, ensure_output_safe, require_keys,
                    resolve_configured_path, sha256, write_json)
from field_semantics import text
from investigation_io import provenance, snapshot_json


FIELD_TYPES = {'str', 'int', 'float', 'hex_int', 'mm_ss_s', 'hh_mm_ss'}
UNMATCHED_POLICIES = {'record_counts', 'fail'}

_INT_RE = re.compile(r'^[+-]?[0-9]+$')
_FLOAT_RE = re.compile(r'^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$')
_HEX_RE = re.compile(r'^(?:0[xX])?[0-9a-fA-F]+$')
_MM_SS_RE = re.compile(r'^(?P<m>[0-9]+):(?P<s>[0-5][0-9])(?:\.(?P<f>[0-9]+))?$')
_HH_MM_SS_RE = re.compile(r'^(?P<h>[0-9]+):(?P<m>[0-5][0-9]):(?P<s>[0-5][0-9])(?:\.(?P<f>[0-9]+))?$')


def _format_decimal(value):
    if value == 0:
        return '0'
    normalized = value.normalize()
    _, _, exponent = normalized.as_tuple()
    if -18 <= exponent <= 30:
        return format(normalized, 'f')
    return str(normalized)


def _parse_field(raw, field_type):
    if field_type == 'str':
        return raw
    stripped = raw.strip()
    if not stripped:
        raise ValueError(f'Empty value for {field_type}')
    if field_type == 'int':
        if not _INT_RE.fullmatch(stripped):
            raise ValueError(f'Invalid base-10 int: {raw!r}')
        return str(int(stripped, 10))
    if field_type == 'float':
        if not _FLOAT_RE.fullmatch(stripped):
            raise ValueError(f'Invalid float: {raw!r}')
        try:
            dec = Decimal(stripped)
        except InvalidOperation as exc:
            raise ValueError(f'Invalid float: {raw!r}') from exc
        if not dec.is_finite():
            raise ValueError(f'Non-finite float: {raw!r}')
        try:
            if not math.isfinite(float(dec)):
                raise ValueError(f'Float overflow: {raw!r}')
        except OverflowError as exc:
            raise ValueError(f'Float overflow: {raw!r}') from exc
        return _format_decimal(dec)
    if field_type == 'hex_int':
        if not _HEX_RE.fullmatch(stripped):
            raise ValueError(f'Invalid hex_int: {raw!r}')
        return str(int(stripped, 16))
    if field_type == 'mm_ss_s':
        match = _MM_SS_RE.fullmatch(stripped)
        if not match:
            raise ValueError(f'Invalid mm_ss_s timestamp: {raw!r}')
        minutes = Decimal(int(match.group('m'), 10))
        sec_text = match.group('s') + ('.' + match.group('f') if match.group('f') is not None else '')
        return _format_decimal(minutes * Decimal(60) + Decimal(sec_text))
    if field_type == 'hh_mm_ss':
        match = _HH_MM_SS_RE.fullmatch(stripped)
        if not match:
            raise ValueError(f'Invalid hh_mm_ss timestamp: {raw!r}')
        hours = Decimal(int(match.group('h'), 10))
        minutes = Decimal(int(match.group('m'), 10))
        sec_text = match.group('s') + ('.' + match.group('f') if match.group('f') is not None else '')
        return _format_decimal(hours * Decimal(3600) + minutes * Decimal(60) + Decimal(sec_text))
    raise ValueError('Unsupported field type: ' + str(field_type))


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
    required = {'schema_version', 'source', 'pattern', 'fields'}
    require_keys(request, required, required | {'unmatched_policy', 'path_base', 'max_examples'}, 'log extract request')
    if type(request['schema_version']) is not int or request['schema_version'] != 1:
        raise ValueError('Expected schema_version 1')
    path_base = request.get('path_base', 'request_dir')
    if path_base not in {'request_dir', 'cwd'}:
        raise ValueError("path_base must be 'request_dir' or 'cwd'")
    max_examples = request.get('max_examples', 20)
    if type(max_examples) is not int or max_examples < 1:
        raise ValueError('max_examples must be a positive integer')
    unmatched_policy = request.get('unmatched_policy', 'record_counts')
    if not isinstance(unmatched_policy, str) or unmatched_policy not in UNMATCHED_POLICIES:
        raise ValueError("unmatched_policy must be 'record_counts' or 'fail'")

    source = request['source']
    require_keys(source, {'path'}, {'path', 'encoding', 'max_lines'}, 'source')
    text(source['path'], 'source path')
    encoding = source.get('encoding', 'utf-8-sig')
    if not isinstance(encoding, str) or not encoding.strip():
        raise ValueError('source.encoding must be a nonempty string')
    try:
        codecs.lookup(encoding)
    except LookupError as exc:
        raise ValueError(f'Unknown source.encoding {encoding!r}') from exc
    max_lines = source.get('max_lines')
    if max_lines is not None and (type(max_lines) is not int or max_lines < 1):
        raise ValueError('source.max_lines must be a positive integer or null')

    raw_pattern = request['pattern']
    rules = []
    if isinstance(raw_pattern, str):
        multi_pattern = False
        pat_str = text(raw_pattern, 'pattern')
        try:
            compiled = re.compile(pat_str)
        except re.error as exc:
            raise ValueError(f'Invalid regex pattern: {exc}') from exc
        rules.append({'rule_id': 'default', 'pattern': pat_str, 'compiled': compiled})
    elif isinstance(raw_pattern, list) and raw_pattern:
        multi_pattern = True
        seen_ids = set()
        for idx, rule in enumerate(raw_pattern):
            ctx = f'pattern[{idx}]'
            require_keys(rule, {'rule_id', 'pattern'}, {'rule_id', 'pattern'}, ctx)
            rule_id = text(rule['rule_id'], ctx + ' rule_id')
            if rule_id != rule_id.strip():
                raise ValueError(ctx + ' rule_id must be a trimmed string')
            if rule_id in seen_ids:
                raise ValueError('Duplicate rule_id: ' + rule_id)
            seen_ids.add(rule_id)
            pat_str = text(rule['pattern'], ctx + ' pattern')
            try:
                compiled = re.compile(pat_str)
            except re.error as exc:
                raise ValueError(f'Invalid regex in {ctx} ({rule_id!r}): {exc}') from exc
            rules.append({'rule_id': rule_id, 'pattern': pat_str, 'compiled': compiled})
    else:
        raise ValueError('pattern must be a regex string or a nonempty list of {rule_id, pattern} rules')

    raw_fields = request['fields']
    if not isinstance(raw_fields, list) or not raw_fields:
        raise ValueError('fields must be a nonempty list of {name, type} definitions')
    reserved = {'source_line', 'rule_id'} if multi_pattern else {'source_line'}
    fields = []
    seen_fields = set()
    for idx, item in enumerate(raw_fields):
        ctx = f'fields[{idx}]'
        require_keys(item, {'name', 'type'}, {'name', 'type'}, ctx)
        name = text(item['name'], ctx + ' name')
        if name != name.strip():
            raise ValueError(ctx + ' name must be a trimmed string')
        if name in reserved:
            raise ValueError(ctx + f' name collides with reserved output column: {name!r}')
        if name in seen_fields:
            raise ValueError('Duplicate field name: ' + name)
        seen_fields.add(name)
        ftype = item['type']
        if not isinstance(ftype, str) or ftype not in FIELD_TYPES:
            raise ValueError(ctx + ' type must be one of: ' + ', '.join(sorted(FIELD_TYPES)))
        fields.append({'name': name, 'type': ftype})

    declared_names = set(seen_fields)
    if not multi_pattern:
        missing = sorted(declared_names - set(rules[0]['compiled'].groupindex.keys()))
        if missing:
            raise ValueError('Declared fields missing from pattern named capture groups: ' + ', '.join(missing))
    else:
        all_groups = set().union(*(r['compiled'].groupindex.keys() for r in rules))
        missing = sorted(declared_names - all_groups)
        if missing:
            raise ValueError('Declared fields missing from all pattern rule capture groups: ' + ', '.join(missing))

    output_columns = (['source_line', 'rule_id'] if multi_pattern else ['source_line']) + [f['name'] for f in fields]
    return {
        'path_base': path_base,
        'max_examples': max_examples,
        'unmatched_policy': unmatched_policy,
        'source': source,
        'encoding': encoding,
        'max_lines': max_lines,
        'multi_pattern': multi_pattern,
        'rules': rules,
        'fields': fields,
        'output_columns': output_columns,
    }


def extract_log_table(request, table_output, *, base=None, protected_inputs=(), extra_checksums=None):
    """Stream a raw log file through explicit regex rules into a line-numbered UTF-8 CSV."""
    cfg = _validate_request(request)
    source_path = resolve_configured_path(cfg['source']['path'], request_dir=base, path_base=cfg['path_base'])
    safe_table_output = ensure_output_safe(table_output, [*protected_inputs, source_path], '.csv')
    before = sha256(source_path)

    total_lines = 0
    matched_lines = 0
    emitted_rows = 0
    unmatched_lines = 0
    parse_error_lines = 0
    truncated_at_max_lines = False
    unmatched_examples = []
    parse_error_examples = []
    per_rule = {
        rule['rule_id']: {'matched_lines': 0, 'emitted_rows': 0, 'parse_error_lines': 0}
        for rule in cfg['rules']
    }

    with _atomic_csv(safe_table_output) as writer:
        writer.writerow(cfg['output_columns'])
        try:
            with source_path.open('r', encoding=cfg['encoding'], errors='strict') as stream:
                for lineno, raw_line in enumerate(stream, 1):
                    if cfg['max_lines'] is not None and lineno > cfg['max_lines']:
                        truncated_at_max_lines = True
                        break
                    total_lines += 1
                    line = raw_line.rstrip('\r\n')
                    matched_rule = None
                    match = None
                    for rule in cfg['rules']:
                        candidate = rule['compiled'].search(line)
                        if candidate is not None:
                            matched_rule = rule
                            match = candidate
                            break
                    if match is None:
                        unmatched_lines += 1
                        if cfg['unmatched_policy'] == 'fail':
                            raise ValueError(
                                f'Unmatched log line at line {lineno} under unmatched_policy="fail"'
                            )
                        if len(unmatched_examples) < cfg['max_examples']:
                            unmatched_examples.append(lineno)
                        continue

                    rule_id = matched_rule['rule_id']
                    matched_lines += 1
                    per_rule[rule_id]['matched_lines'] += 1
                    groups = match.groupdict()

                    parsed_values = []
                    failed_field = None
                    for field in cfg['fields']:
                        fname = field['name']
                        raw_val = groups.get(fname)
                        if raw_val is None:
                            parsed_values.append('')
                            continue
                        try:
                            parsed_values.append(_parse_field(raw_val, field['type']))
                        except ValueError as exc:
                            failed_field = (fname, field['type'], raw_val, str(exc))
                            break

                    if failed_field is not None:
                        parse_error_lines += 1
                        per_rule[rule_id]['parse_error_lines'] += 1
                        if len(parse_error_examples) < cfg['max_examples']:
                            entry = {
                                'source_line': lineno,
                                'field': failed_field[0],
                                'type': failed_field[1],
                                'raw_value': failed_field[2],
                                'reason': failed_field[3],
                            }
                            if cfg['multi_pattern']:
                                entry['rule_id'] = rule_id
                            parse_error_examples.append(entry)
                        continue

                    prefix = [str(lineno), rule_id] if cfg['multi_pattern'] else [str(lineno)]
                    writer.writerow(prefix + parsed_values)
                    emitted_rows += 1
                    per_rule[rule_id]['emitted_rows'] += 1
        except UnicodeDecodeError as exc:
            raise ValueError(
                f'Could not decode {source_path.name} with encoding {cfg["encoding"]!r}: {exc}. '
                f'Specify an explicit source.encoding (e.g. "gb18030" or "utf-8").'
            ) from exc

        if sha256(source_path) != before:
            raise ValueError('Source log changed during extraction: ' + str(source_path))
        if extra_checksums:
            for check_path, expected_hash in extra_checksums.items():
                if not Path(check_path).is_file() or sha256(check_path) != expected_hash:
                    raise ValueError('Input artifact changed during log extraction: ' + str(check_path))

    table_digest = sha256(safe_table_output)
    return {
        'schema_version': 1,
        'configuration': request,
        'source': {
            'path': str(source_path),
            'sha256': before,
            'encoding': cfg['encoding'],
            'max_lines': cfg['max_lines'],
            'truncated_at_max_lines': truncated_at_max_lines,
        },
        'table_output': {
            'path': str(safe_table_output),
            'sha256': table_digest,
            'columns': cfg['output_columns'],
            'rows': emitted_rows,
        },
        'multi_pattern': cfg['multi_pattern'],
        'total_lines': total_lines,
        'matched_lines': matched_lines,
        'emitted_rows': emitted_rows,
        'unmatched_lines': unmatched_lines,
        'parse_error_lines': parse_error_lines,
        'unmatched_examples': unmatched_examples,
        'parse_error_examples': parse_error_examples,
        'per_rule': per_rule,
        'inputs_unchanged': True,
        'scope': [
            'Extracts only lines matching the explicitly declared regular expression(s); unmatched lines are counted (or fail extraction under unmatched_policy="fail") and never inferred.',
            'In multi-pattern mode, rules are evaluated in declared order and the first matching rule wins.',
            'Lines matching a regex whose captured field fails its declared type parser are counted in parse_error_lines and excluded from the output CSV rather than coerced or zero-filled.',
            'mm_ss_s and hh_mm_ss convert textual clock tokens to exact decimal seconds without inferring midnight rollovers, dates, or clock synchronization.',
            'Line-number example lists are bounded by max_examples; reported line counts are exact totals over all scanned lines.',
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

    result = extract_log_table(
        request,
        args.table_output,
        base=request_path.parent,
        protected_inputs=[request_path, *tool_files],
        extra_checksums={request_path: request_digest},
    )
    src_path = Path(result['source']['path'])
    result['provenance'] = provenance(request_path, [src_path], tool_files)

    if sha256(request_path) != request_digest or sha256(src_path) != result['source']['sha256']:
        raise ValueError('Input changed during log extraction; refusing to publish stale audit')
    write_json(args.output, result, [request_path, src_path, *tool_files, Path(result['table_output']['path'])])


if __name__ == '__main__':
    main()
