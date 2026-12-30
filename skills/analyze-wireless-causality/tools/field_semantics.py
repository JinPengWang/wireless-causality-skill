"""Bind explicit field definitions to a table; report availability, not semantic truth."""
import argparse
import math
import re
from pathlib import Path
from common import ensure_output_safe, read_json, require_keys, sha256, table_rows, write_json


def text(value, label):
    if not isinstance(value, str) or not value.strip() or value.strip().startswith(('REPLACE_', 'TODO', 'TBD')):
        raise ValueError('Supply a resolved nonempty ' + label)
    return value


def strings(value, label, nonempty=False):
    if not isinstance(value, list) or nonempty and not value:
        raise ValueError('Supply a ' + label + ' list')
    for entry in value:
        text(entry, label)
    return value


def file_descriptor(spec, base, label):
    require_keys(spec, {'path', 'sha256'}, {'path', 'sha256'}, label)
    path = (base / text(spec['path'], label + ' path')).resolve()
    if not isinstance(spec['sha256'], str) or not re.fullmatch(r'[0-9a-fA-F]{64}', spec['sha256']):
        raise ValueError('Declare a SHA256 for ' + label)
    if not path.is_file() or sha256(path) != spec['sha256'].lower():
        raise ValueError('Missing or changed ' + label + ': ' + str(path))
    return path, spec['sha256'].lower()


def finite_scalar(value):
    return (value is None or type(value) in (str, int, bool)
            or type(value) is float and math.isfinite(value))


def validate_profile(profile):
    require_keys(profile, {'schema_version', 'id', 'applicability', 'references', 'fields'},
                 {'schema_version', 'id', 'applicability', 'references', 'fields'}, 'field profile')
    if type(profile['schema_version']) is not int or profile['schema_version'] != 1:
        raise ValueError('Field profile schema_version must be 1')
    text(profile['id'], 'profile id')
    text(profile['applicability'], 'profile applicability')
    if not isinstance(profile['references'], list) or not profile['references']:
        raise ValueError('Declare profile reference artifacts')
    references = set()
    for reference in profile['references']:
        require_keys(reference, {'id', 'path', 'sha256'}, {'id', 'path', 'sha256'}, 'profile reference')
        identity = text(reference['id'], 'reference id')
        if identity in references:
            raise ValueError('Reference ids must be unique')
        references.add(identity)
    if not isinstance(profile['fields'], list) or not profile['fields']:
        raise ValueError('Declare field definitions')
    identities, columns = set(), set()
    required = {'id', 'columns', 'meaning', 'unit', 'kind', 'direction', 'time_support', 'limitations', 'references'}
    for field in profile['fields']:
        require_keys(field, required, required | {'role', 'derivation', 'missing_values'}, 'field definition')
        identity = text(field['id'], 'field id')
        if not re.fullmatch(r'[A-Za-z0-9_-]+', identity) or identity in identities:
            raise ValueError('Use distinct stable field ids')
        identities.add(identity)
        names = strings(field['columns'], 'column aliases', True)
        if len(set(names)) != len(names) or columns.intersection(names):
            raise ValueError('A column must not bind to multiple field definitions or aliases')
        if any(name != name.strip() for name in names):
            raise ValueError('Use exact stripped table column names')
        columns.update(names)
        text(field['meaning'], 'field meaning')
        for key in ('unit', 'kind', 'direction', 'time_support', 'role', 'derivation'):
            if field.get(key) is not None:
                text(field[key], 'field ' + key)
        strings(field['limitations'], 'interpretation limitations')
        if not isinstance(field['references'], list) or not field['references']:
            raise ValueError('Give field reference locators, including for unresolved meanings')
        for ref in field['references']:
            require_keys(ref, {'id', 'locator'}, {'id', 'locator'}, 'field reference')
            if ref['id'] not in references:
                raise ValueError('Unknown field reference id')
            text(ref['locator'], 'reference locator')
        missing = field.get('missing_values', [])
        if not isinstance(missing, list) or not all(map(finite_scalar, missing)):
            raise ValueError('Declare missing_values as finite scalar values')
    return profile


def load_profile(spec, base):
    profile_path, profile_hash = file_descriptor(spec, base, 'profile')
    profile = validate_profile(read_json(profile_path))
    reference_artifacts = []
    for ref in profile['references']:
        ref_path, ref_hash = file_descriptor({k: ref[k] for k in ('path', 'sha256')}, profile_path.parent, 'reference')
        reference_artifacts.append({'id': ref['id'], 'path': str(ref_path), 'sha256': ref_hash})
    descriptor = {'id': profile['id'], 'path': str(profile_path), 'sha256': profile_hash,
                  'applicability': profile['applicability']}
    return profile['fields'], descriptor, reference_artifacts


def check_artifacts(artifacts):
    for item in artifacts:
        if not Path(item['path']).is_file() or sha256(item['path']) != item['sha256']:
            raise ValueError('An input changed during field semantics processing: ' + item['path'])


def cell_status(value, missing_values):
    if value is None or isinstance(value, str) and not value.strip():
        return 'blank'
    if any(type(value) is type(code) and value == code for code in missing_values):
        return 'declared_missing'
    return 'observed'


def coverage():
    return {'observed': 0, 'blank': 0, 'declared_missing': 0}


def field_matches(definitions, names):
    available = set(names)
    for definition in definitions:
        yield definition, [name for name in definition['columns'] if name in available]


def filter_type(value):
    # XLSX stores whole and fractional numbers together. Boolean cells are distinct.
    return 'number' if type(value) in (int, float) else type(value).__name__


class SourceSelection:
    """Stream one table with explicit eligibility and optional reviewed missing codes."""

    def __init__(self, source, *, base=None):
        self.source = source
        self.scanned = self.selected = 0
        self.bindings = {}
        self.provenance = {}
        profile_base = Path.cwd() if base is None else Path(base)
        if 'field_profile' in source:
            self.definitions, descriptor, refs = load_profile(source['field_profile'], profile_base)
            self.provenance['field_profile'] = {**descriptor, 'reference_artifacts': refs, 'bindings': self.bindings}
        where = source.get('where', {})
        if not isinstance(where, dict):
            raise ValueError('where must map exact headers to nonempty eligibility lists')
        self.allowed = {}
        self.observed_types = {}
        for name, values in where.items():
            if (not isinstance(name, str) or not name.strip() or not isinstance(values, list) or not values
                    or not all(map(finite_scalar, values))):
                raise ValueError('where requires exact headers and nonempty lists of finite scalar values')
            if Path(source['path']).suffix.lower() in {'.csv', '.tsv'} and any(type(v) is not str for v in values):
                raise ValueError(f'where type mismatch for {name!r}. CSV/TSV cells are text. Quote each filter value.')
            self.allowed[name] = {(filter_type(v), v) for v in values}
            self.observed_types[name] = set()

    def bind(self, names):
        if not self.provenance:
            return
        absent = []
        for field, matches in field_matches(self.definitions, names):
            if len(matches) > 1:
                raise ValueError(f"Ambiguous field_profile aliases for {field['id']}: {matches}")
            if not matches:
                absent.append(field['id'])
                continue
            name = matches[0]
            codes = field.get('missing_values', [])
            # A numeric filter may also select a whole-number cell. Reject an
            # ambiguous request even though missing codes mask exact types only.
            filters = self.allowed.get(name, set())
            if (any(cell_status(v, []) != 'observed' for _, v in filters)
                    or any((filter_type(code), code) in filters for code in codes)):
                raise ValueError(f'where on {name!r} requests a blank or declared missing value. Review field_profile.')
            self.bindings[name] = {'field_id': field['id'], 'missing_values': codes,
                                   'scanned': coverage(), 'selected': coverage()}
        if not self.bindings:
            raise ValueError('No field_profile aliases bind to this table. Check the source and profile version.')
        self.provenance['field_profile']['absent_field_ids'] = absent
        self.provenance['field_profile']['unmapped_columns'] = [name for name in names if name not in self.bindings]

    def rows(self, required):
        src = self.source
        for rowno, row in table_rows(src['path'], src.get('sheet'), src.get('header_row', 1),
                                    set(required) | self.allowed.keys(), on_header=self.bind,
                                    encoding=src.get('encoding', 'utf-8-sig')):
            self.scanned += 1
            states = {}
            for name, binding in self.bindings.items():
                status = cell_status(row[name], binding['missing_values'])
                states[name] = status
                binding['scanned'][status] += 1
                if status != 'observed':
                    row[name] = None
            eligible = True
            for name, choices in self.allowed.items():
                value = row[name]
                kind = filter_type(value)
                if value is not None:
                    self.observed_types[name].add(kind)
                if (kind, value) not in choices:
                    eligible = False
            if eligible:
                self.selected += 1
                for name, status in states.items():
                    self.bindings[name]['selected'][status] += 1
                yield rowno, row
        for name, choices in self.allowed.items():
            requested = {kind for kind, v in choices if v is not None}
            observed = self.observed_types[name]
            if self.scanned and requested and not observed.intersection(requested):
                raise ValueError(f'where type mismatch for {name!r}. Requested {sorted(requested)}, '
                                 f'observed nonmissing types {sorted(observed)}. Check the filter and missing codes.')
        if self.provenance:
            descriptor = self.provenance['field_profile']
            check_artifacts([descriptor, *descriptor['reference_artifacts']])


def inspect_fields(request, base=None):
    """Paths are request-relative. Reference artifact paths are profile-relative."""
    base = Path.cwd() if base is None else Path(base)
    require_keys(request, {'schema_version', 'source', 'profile'}, {'schema_version', 'source', 'profile'}, 'semantics request')
    if type(request['schema_version']) is not int or request['schema_version'] != 1:
        raise ValueError('Semantics request schema_version must be 1')
    source = request['source']
    require_keys(source, {'path'}, {'path', 'sheet', 'header_row', 'encoding'}, 'source')
    path = (base / text(source['path'], 'source path')).resolve()
    before = sha256(path)
    definitions, descriptor, reference_artifacts = load_profile(request['profile'], base)
    fields, headers = [], []

    def bind(names):
        headers.extend(names)
        for definition, matches in field_matches(definitions, names):
            column = matches[0] if len(matches) == 1 else None
            fields.append({**definition, 'column': column, 'matching_columns': matches,
                           'availability': 'ambiguous' if len(matches) > 1 else 'missing' if not matches else 'empty',
                           'coverage': coverage() if column else None,
                           'source_rows': [],
                           'unresolved_aspects': [k for k in ('unit', 'kind', 'direction', 'time_support') if definition[k] is None]})

    rows = 0
    for rowno, row in table_rows(path, source.get('sheet'), source.get('header_row', 1),
                                 on_header=bind, encoding=source.get('encoding', 'utf-8-sig')):
        rows += 1
        for field in fields:
            if field['column'] is None:
                continue
            status = cell_status(row[field['column']], field.get('missing_values', []))
            field['coverage'][status] += 1
            if status == 'observed':
                field['availability'] = 'observed'
                if len(field['source_rows']) < 3:
                    field['source_rows'].append(rowno)
    check_artifacts([{'path': str(path), 'sha256': before}, descriptor, *reference_artifacts])
    mapped = {name for field in fields for name in field['matching_columns']}
    return {'schema_version': 1,
            'source': {'path': str(path), 'sha256': before, 'sheet': source.get('sheet'),
                       'header_row': source.get('header_row', 1), 'rows': rows, 'columns': headers},
            'profile': descriptor,
            'reference_artifacts': reference_artifacts, 'fields': fields,
            'unmapped_columns': [name for name in headers if name not in mapped],
            'semantic_truth_verified_by_software': False, 'reference_locators_verified_by_software': False,
            'scope': ['Explicit definitions and exact aliases only; meanings, units and device versions are not inferred.',
                      'Observed means a present nonblank/non-sentinel value, not a valid or independent measurement.',
                      'Reference hashes check bytes; declared source locators and semantic applicability require review.',
                      'No conversions, derivation evaluation, filling, resampling, deduplication or root-cause classification.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    request_path = Path(args.request).resolve()
    request_hash = sha256(request_path)
    result = inspect_fields(read_json(request_path), request_path.parent)
    inputs = [request_path, Path(__file__), Path(__file__).with_name('common.py'),
              result['source']['path'], result['profile']['path']]
    inputs += [ref['path'] for ref in result['reference_artifacts']]
    ensure_output_safe(args.output, inputs, '.json')
    if sha256(request_path) != request_hash:
        raise ValueError('Request changed during field semantics inspection')
    write_json(args.output, result, inputs)


if __name__ == '__main__':
    main()
