"""Map reviewed, long-form event tables to observed control marks or timing diagnostics."""
import argparse
import hashlib
import json
import math
from collections import Counter
from decimal import Decimal, DecimalException, Inexact, localcontext
from pathlib import Path

from common import finite_number, known_identity, require_keys, sha256, source_paths, write_json
from control_response import MARKS, PHASES, analyze
from field_semantics import SourceSelection, check_artifacts, text
from investigation_io import provenance, snapshot_json


IDS = ('unit_id', 'episode_id', 'control')
SCALE = {'s': Decimal(1), 'ms': Decimal('1e-3'), 'us': Decimal('1e-6'), 'ns': Decimal('1e-9')}


def _name(value, label):
    if not known_identity(value) or value != value.strip():
        raise ValueError('Missing or ambiguous ' + label)
    return text(value, label)


def _cell(value, role):
    # Excel numeric IDs must be exact integers. Text preserves leading zeroes.
    if type(value) in (int, float) and abs(value) < 2**53 and int(value) == value:
        return str(int(value))
    return _name(value, role)


def _check_type(kinds, role, label, original, locator):
    numeric = not isinstance(original, str)
    if kinds.setdefault((role, label), numeric) != numeric:
        raise ValueError(f'Ambiguous text/numeric {role} at {locator}')


def _validate(spec):
    required = {'path', 'columns', 'stage_map', 'mapping_basis', 'time_unit'}
    require_keys(spec, required, required | {'sheet', 'header_row', 'encoding', 'field_profile', 'where',
                                           'clock_id', 'uncertainty', 'sha256'}, 'control source')
    _name(spec['mapping_basis'], 'event mapping and timing basis')
    cols = spec['columns']
    required = {*IDS, 'event'}
    require_keys(cols, required, required | {'clock_id', 'time', 'time_lo', 'time_hi'}, 'columns')
    names = [_name(v, 'column header') for v in cols.values()]
    if len(names) != len(set(names)):
        raise ValueError('Each column must have a distinct role')
    if ('clock_id' in cols) == ('clock_id' in spec):
        raise ValueError('Supply exactly one clock_id constant or column')
    if 'clock_id' in spec:
        _name(spec['clock_id'], 'clock_id')
    times = cols.keys() & {'time', 'time_lo', 'time_hi'}
    if times not in ({'time'}, {'time_lo', 'time_hi'}) or ('time' in times and 'uncertainty' not in spec):
        raise ValueError('Map time with explicit uncertainty, or both time_lo and time_hi')
    uncertainty = spec.get('uncertainty', 0)
    if type(uncertainty) not in (int, float) or finite_number(uncertainty, 'uncertainty') < 0:
        raise ValueError('Use a nonnegative numeric uncertainty in source time units')
    if not isinstance(spec['time_unit'], str) or spec['time_unit'] not in SCALE:
        raise ValueError('time_unit must be s, ms, us or ns')
    mapping = spec['stage_map']
    if not isinstance(mapping, dict) or not mapping:
        raise ValueError('Supply a nonempty stage_map')
    for code, stage in mapping.items():
        _name(code, 'event code')
        if not isinstance(stage, str) or stage not in MARKS:
            raise ValueError('Unknown control mark for ' + code)
        if code.casefold() in MARKS and code.casefold() != stage:
            raise ValueError('Conflicting mapping of a reserved stage name: ' + code)


def _endpoint(value, direction):
    # The consumer uses Decimal(str(JSON number)). Round outwards on that scale.
    numeric = finite_number(value, 'time in seconds')
    if (Decimal(str(numeric)) - value) * direction < 0:
        numeric = math.nextafter(numeric, direction * math.inf)
    return finite_number(numeric, 'time in seconds')


def _bounds(row, spec):
    cols = spec['columns']
    lo, hi = (('time', 'time') if 'time' in cols else ('time_lo', 'time_hi'))
    for field in (lo, hi):
        finite_number(row[cols[field]], field)
    low, high = (Decimal(str(row[cols[field]])) for field in (lo, hi))
    if low > high:
        raise ValueError('Reversed time bounds')
    delta, scale = Decimal(str(spec.get('uncertainty', 0))), SCALE[spec['time_unit']]
    with localcontext() as context:
        context.traps[Inexact] = True
        return [_endpoint((low - delta) * scale, -1), _endpoint((high + delta) * scale, 1)]


def _budget_map(budgets):
    if not isinstance(budgets, dict):
        raise ValueError('Map budgets by exact control')
    for control, phases in budgets.items():
        _name(control, 'control')
        require_keys(phases, set(), PHASES, 'policy phases')
        for rule in phases.values():
            require_keys(rule, {'basis', 'limit_s'}, {'basis', 'limit_s'}, 'policy budget')
            _name(rule['basis'], 'policy basis')
            limit = rule['limit_s']
            if type(limit) not in (int, float) or finite_number(limit, 'limit_s') < 0:
                raise ValueError('Use a nonnegative numeric policy budget in seconds')
    return budgets


def build(request, base=None):
    """Return control_response data. Table and profile paths are relative to base (default cwd)."""
    required = {'schema_version', 'sources'}
    require_keys(request, required, required | {'budgets'}, 'control log request')
    if type(request['schema_version']) is not int or request['schema_version'] != 1:
        raise ValueError('Expected schema_version 1')
    if not isinstance(request['sources'], list) or not request['sources']:
        raise ValueError('Supply a nonempty sources array')
    budgets = _budget_map(request.get('budgets', {}))
    raw = json.dumps(request, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    configuration_hash = hashlib.sha256(raw.encode('utf-8')).hexdigest()
    base = Path.cwd() if base is None else Path(base)
    sources, artifacts, episodes = [], {}, {}
    rows_seen, stages_seen, id_types = {}, {}, {}
    tables = []
    for spec in request['sources']:
        _validate(spec)
        path = (base / text(spec['path'], 'table path')).resolve()
        digest = sha256(path)
        if spec.get('sha256', digest) != digest:
            raise ValueError('Changed control table: ' + str(path))
        tables.append((spec, path, digest))
    # Track row overlap only when a table occurs more than once.
    digests = Counter(d for _, _, d in tables)
    for index, (spec, path, digest) in enumerate(tables):
        repeated = digests[digest] > 1
        source = {**spec, 'path': str(path)}
        if 'field_profile' in spec:
            profile = spec['field_profile']
            require_keys(profile, {'path', 'sha256'}, {'path', 'sha256'}, 'field_profile')
            source['field_profile'] = {**profile, 'path': str((base / text(profile['path'], 'profile path')).resolve())}
        selection = SourceSelection(source)
        audit = {'kind': 'control_log', 'path': str(path), 'sha256': digest,
                 'configuration_sha256': configuration_hash, 'configuration': spec,
                 'invalid_rows': [], 'unmapped_rows': [], 'mapped_rows': 0, **selection.provenance}
        sources.append(audit)
        cols, code_types = spec['columns'], {}
        for rowno, row in selection.rows(cols.values()):
            locator = f'sources[{index}] row {rowno}'
            if repeated:
                # An implicit single sheet and its explicit name identify the same records.
                sheets = rows_seen.setdefault((digest, rowno), set())
                sheet = spec.get('sheet')
                if sheet in sheets or None in sheets or (sheets and sheet is None):
                    raise ValueError('Overlapping source selection at ' + locator)
                sheets.add(sheet)
            try:
                code = _cell(row[cols['event']], 'event')
                if code not in spec['stage_map']:
                    audit['unmapped_rows'].append({'row': rowno, 'event': code})
                    continue
                identity = tuple(_cell(row[cols[k]], k) for k in IDS)
            except ValueError as exc:
                audit['invalid_rows'].append({'row': rowno, 'reason': str(exc)})
                continue
            _check_type(code_types, 'event', code, row[cols['event']], locator)
            for role, value in zip(IDS, identity):
                _check_type(id_types, role, value, row[cols[role]], locator)
            stage = spec['stage_map'][code]
            key = (*identity, stage)
            # A bad timestamp cannot turn a second observation into a unique one.
            if key in stages_seen:
                raise ValueError(f'Duplicate {stage} for {identity}: {stages_seen[key]} and {locator}')
            stages_seen[key] = locator
            try:
                raw_clock = spec['clock_id'] if 'clock_id' in spec else row[cols['clock_id']]
                clock = _cell(raw_clock, 'clock_id')
                bounds = _bounds(row, spec)
            except (ValueError, DecimalException) as exc:
                audit['invalid_rows'].append({'row': rowno, 'stage': stage, 'reason': str(exc)})
                continue
            _check_type(id_types, 'clock_id', clock, raw_clock, locator)
            episode = episodes.setdefault(identity, {**dict(zip(IDS, identity)), 'marks': {}})
            episode['marks'][stage] = {'clock_id': clock, 'bounds_s': bounds,
                                       'evidence': f"{locator}, {cols['event']}={code!r}, {spec['mapping_basis']}"}
            audit['mapped_rows'] += 1
        audit.update(scanned_rows=selection.scanned, selected_rows=selection.selected)
        if 'field_profile' in audit:
            profile = audit['field_profile']
            for artifact in [profile, *profile['reference_artifacts']]:
                kind = 'field_profile' if artifact is profile else 'reference'
                key = (artifact['path'], artifact['sha256'])
                artifacts[key] = {'kind': kind, 'path': key[0], 'sha256': key[1]}

    sources.extend(artifacts.values())
    check_artifacts(sources)
    if not episodes:
        counts = [(s['selected_rows'], len(s['invalid_rows']), len(s['unmapped_rows']))
                  for s in sources if s['kind'] == 'control_log']
        raise ValueError(f'No usable marks. Per source (selected, invalid, unmapped): {counts}')
    unused = budgets.keys() - {r['control'] for r in episodes.values()}
    if unused:
        raise ValueError('No usable marks for configured controls: ' + ', '.join(sorted(unused)))
    for episode in episodes.values():
        if episode['control'] in budgets:
            episode['budgets'] = budgets[episode['control']]
    return {'schema_version': 1, 'episodes': list(episodes.values()), 'sources': sources}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--diagnose', action='store_true', help='Also calculate timing and review the evidence')
    args = parser.parse_args()
    request_path = Path(args.request).resolve()
    request, digest = snapshot_json(request_path)
    modules = [Path(__file__).with_name(name) for name in (
        'control_log.py', 'control_response.py', 'control_diagnosis.py',
        'field_semantics.py', 'common.py', 'investigation_io.py')]
    tools = [{'path': str(path.resolve()), 'sha256': sha256(path)} for path in modules]
    data = build(request, request_path.parent)
    paths = source_paths(data)
    data['sources'].append({'kind': 'request', 'path': str(request_path), 'sha256': digest, 'tools': tools})
    result = data
    if args.diagnose:
        result = analyze({'schema_version': 1, 'data': {'embedded': True}}, data)
        result.update(configuration=request, sources=data['sources'], inputs_unchanged=True,
                      provenance=provenance(request_path, paths, modules))
    check_artifacts([*data['sources'], *tools])
    write_json(args.output, result, [request_path, *paths, *modules])


if __name__ == '__main__':
    main()
