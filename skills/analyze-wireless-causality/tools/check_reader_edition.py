"""Check declared HTML reader coverage and edition binding without executing renderers.

This opt-in check complements layout and substantive review. Markers establish
declared structural coverage, not the truth of prose or of an arbitrary plot.
Custom layouts retain a standard companion for the existing portable exporter.
"""
import argparse
import base64
import copy
import hashlib
import re
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from common import ensure_output_safe, read_json, require_keys, sha256, write_json
from check_report_layout import local_path
from evidence_model import protected_artifacts, validate_evidence
from reexport_report import settings_digest
from report_design import load_theme, presentation_options
from report_labels import labels, result_evidence_label
from report_writer import Writer, anchor, table_caption
from result_report import claim_text, evidence_reference, reader_index, section_items
from review_records import review_cues, validate_review_records


def normalized(text):
    return ' '.join(str(text).split())


class ReaderHTML(HTMLParser):
    """A small structural parser; it deliberately does not simulate CSS/browser layout."""
    VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}

    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.root = {'tag': 'document', 'attrs': {}, 'children': [], 'parent': None}
        self.stack = [self.root]
        self.nodes = []
        self.errors = []
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        node = {'tag': tag, 'attrs': dict(attrs), 'children': [], 'parent': self.stack[-1]}
        self.stack[-1]['children'].append(node)
        self.nodes.append(node)
        if tag in {'script', 'iframe', 'object', 'embed', 'link', 'form', 'base'} or any(k.lower().startswith('on') for k, _ in attrs):
            self.errors.append('Active or external resource element: '+tag)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack)-1, 0, -1):
            if self.stack[index]['tag'] == tag:
                del self.stack[index:]
                return

    def handle_data(self, text):
        self.stack[-1]['children'].append(text)

    @staticmethod
    def exposed(node):
        current = node
        while current is not None:
            attrs = current['attrs']
            if current['tag'] in {'head', 'script', 'style', 'template'} or 'hidden' in attrs or attrs.get('aria-hidden', '').lower() == 'true':
                return False
            current = current['parent']
        return True

    @classmethod
    def text(cls, node):
        if not cls.exposed(node):
            return ''
        return ' '.join(x if isinstance(x, str) else cls.text(x) for x in node['children'])

    @staticmethod
    def descendants(node):
        for child in node['children']:
            if isinstance(child, dict):
                yield child
                yield from ReaderHTML.descendants(child)


def legacy_table_notes(document, table):
    """Recognize the note immediately after an older standard table wrapper."""
    wrapper = table['parent']
    if 'table-wrap' not in (wrapper['attrs'].get('class') or '').split():
        return []
    siblings = wrapper['parent']['children']
    position = next(i for i, node in enumerate(siblings) if node is wrapper)
    notes = []
    for node in siblings[position+1:]:
        if isinstance(node, str):
            if node.strip():
                break
            continue
        if node['tag'] != 'p' or 'meta' not in (node['attrs'].get('class') or '').split():
            break
        if document.exposed(node):
            notes.append(node)
    return notes


def result_sections_match(document, settings, report, ledger_base, reader, display, label):
    def text_of(nodes):
        return normalized(' '.join(document.text(node) for node in nodes))

    def marked_text(nodes, marker, key):
        return text_of(node for node in nodes if node['attrs'].get(marker) == key)

    section_field = 'data-reader-section-field'
    titles = [node for node in document.nodes if node['tag'] == 'h1' and document.exposed(node)]
    if len(titles) != 1 or text_of(titles) != normalized(display(report.get('title', label['title']))):
        return False
    questions = [node for node in document.nodes
                 if node['attrs'].get(section_field) == 'question' and document.exposed(node)]
    if not questions:
        questions = [node for node in titles[0]['parent']['children']
                     if isinstance(node, dict) and node['tag'] == 'p' and document.exposed(node)
                     and 'lead' in (node['attrs'].get('class') or '').split()]
    if text_of(questions) != normalized(display(report['question'])):
        return False
    for key, content in (('summary', settings['summary']), ('scope', report['scope']), ('scope-limit', report['limitations'])):
        if marked_text(document.nodes, section_field, key) != normalized(display(content)):
            return False
    visible = [node for node in document.nodes
               if 'data-reader-section' in node['attrs'] and document.exposed(node)]
    if [node['attrs']['data-reader-section'] for node in visible] != [s['id'] for s in settings['result_sections']]:
        return False
    sidecar = settings['claim_index'] == 'sidecar'
    if sidecar:
        audit_ids = [node for node in document.nodes if document.exposed(node)
                     and node['attrs'].get(section_field) == 'evidence_id']
        if len(audit_ids) != len(visible):
            return False
    items = section_items(report) if not sidecar else {}
    for node, section in zip(visible, settings['result_sections']):
        nodes = [child for child in document.descendants(node) if document.exposed(child)]
        headings = [child for child in nodes if child['tag'] == 'h3']
        if (len(headings) != 1 or headings[0]['attrs'].get('id') != anchor('result', section['id'])
                or normalized(document.text(headings[0])) != normalized(display(section['title']))):
            return False
        if any(marked_text(nodes, section_field, key) != normalized(display(section.get(key, '')))
               for key in ('result', 'limitations', 'next_step')):
            return False
        expected_readings = set()
        for kind, expected in (
            ('figure', [figure['id'] for figure in section['figures']]),
            ('table', [table['logical_id'] for table in section['tables']]),
        ):
            marker = 'data-reader-'+kind
            if [child['attrs'][marker] for child in nodes if marker in child['attrs']] != expected:
                return False
            expected_readings.update(kind+':'+key for key in expected)
        reading_marker = 'data-reader-reading'
        actual_readings = {child['attrs'][reading_marker] for child in nodes if reading_marker in child['attrs']}
        if actual_readings != expected_readings or any(
                marked_text(nodes, reading_marker, key) != normalized(display(settings['readings'][key]))
                for key in expected_readings):
            return False
        figure_nodes = [child for child in nodes if 'data-reader-figure' in child['attrs']]
        for child, figure in zip(figure_nodes, section['figures']):
            expected = f"{label['figure']} {figure['number']}. {display(figure['caption'])}"
            if child['tag'] == 'img':
                if normalized(child['attrs'].get('alt', '')) != normalized(expected):
                    return False
            else:
                captions = [caption for caption in document.descendants(child)
                            if caption['tag'] == 'figcaption' and document.exposed(caption)]
                if len(captions) != 1 or normalized(document.text(captions[0])) != normalized(expected):
                    return False
        table_nodes = [child for child in nodes if 'data-reader-table' in child['attrs']]
        notes_by_part = defaultdict(list)
        for child in nodes:
            if 'data-reader-table-note' in child['attrs']:
                notes_by_part[child['attrs']['data-reader-table-note']].append(child)
        if notes_by_part and notes_by_part.keys() != {part['id'] for part in section['tables']}:
            return False
        for table, part in zip(table_nodes, section['tables']):
            captions = [child for child in table['children']
                        if isinstance(child, dict) and child['tag'] == 'caption' and document.exposed(child)]
            if len(captions) != 1 or text_of(captions) != normalized(display(table_caption(part, label))):
                return False
            notes = notes_by_part[part['id']] if notes_by_part else legacy_table_notes(document, table)
            if text_of(notes) != normalized(display(part['note'])):
                return False
        actual_evidence = [child for child in nodes if 'data-reader-evidence' in child['attrs']]
        if sidecar:
            ids = [child for child in nodes if child['attrs'].get(section_field) == 'evidence_id']
            if (actual_evidence or len(ids) != 1
                    or normalized(document.text(ids[0])) != normalized(result_evidence_label(section['id'], label))
                    or any(child['tag'] == 'a' for child in document.descendants(ids[0]))):
                return False
            continue
        if len(actual_evidence) != len(section['evidence']):
            return False
        for child, ref in zip(actual_evidence, section['evidence']):
            identity, path, description = evidence_reference(items, ref, ledger_base)
            links = [link for link in document.descendants(child)
                     if link['tag'] == 'a' and document.exposed(link)]
            if child['attrs']['data-reader-evidence'] != identity or len(links) != 1:
                return False
            try:
                href = links[0]['attrs'].get('href', '')
                if local_path(href, reader.parent) != path.resolve() or urlsplit(href).fragment:
                    return False
            except ValueError:
                return False
            if normalized(document.text(links[0])) != normalized(description):
                return False
        link_targets = {link['attrs'].get('href') for link in nodes if link['tag'] == 'a'}
        if any('#'+anchor('claim', key) not in link_targets for key in section['claim_ids']):
            return False
    return True


def print_companion_matches(document, audit_name):
    labels = [node for node in document.nodes if document.exposed(node)
              and 'print-companion-label' in (node['attrs'].get('class') or '').split()]
    if len(labels) != 1:
        return False
    node = labels[0]
    if any(not isinstance(child, str) for child in node['children']) or ''.join(node['children']) != audit_name:
        return False
    while node is not None:
        if node['tag'] == 'a':
            return False
        node = node['parent']
    return True


def check(request, base):
    """Return mechanical checks, explicit remaining work and protected input paths.

    Invalid request/evidence declarations raise ValueError. Edition mismatches
    return failed checks, so callers can preserve useful diagnostic results.
    No renderer, packaged Python or external URL is executed or fetched.
    """
    require_keys(request, {'schema_version', 'ledger', 'presentation', 'reader', 'audit', 'renderer'},
                 {'schema_version', 'ledger', 'presentation', 'reader', 'audit', 'renderer', 'theme',
                  'snapshot_manifest', 'standard_companion'}, 'reader edition request')
    if request['schema_version'] != 1 or type(request['schema_version']) is not int:
        raise ValueError('Reader edition request schema_version must be 1')
    base = Path(base).resolve()
    observed = {}

    def descriptor(value):
        require_keys(value, {'path', 'sha256'}, {'path', 'sha256'}, 'hashed artifact')
        if not isinstance(value['path'], str) or not value['path'].strip() or not re.fullmatch(r'[0-9a-f]{64}', str(value['sha256'])):
            raise ValueError('Artifact needs a local path and lowercase SHA256')
        path = (base/value['path']).resolve()
        if not path.is_file() or sha256(path) != value['sha256']:
            raise ValueError('Missing or changed declared artifact: '+str(path))
        previous = observed.setdefault(path, value['sha256'])
        if previous != value['sha256']:
            raise ValueError('Conflicting artifact hashes: '+str(path))
        return path

    ledger, config, reader, audit_path = [descriptor(request[key]) for key in ['ledger', 'presentation', 'reader', 'audit']]
    if reader.suffix.lower() != '.html':
        raise ValueError('Reader structural checks support offline HTML; PDF/layout review is separate')
    theme_path = descriptor(request['theme']) if 'theme' in request else None
    report, presentation = read_json(ledger), read_json(config)
    if presentation.get('schema_version') not in (2, 3):
        raise ValueError('This reader check requires presentation v2 or v3')
    numeric = {}
    validate_evidence(report, ledger.parent, _numerical_results=numeric)
    theme = load_theme(theme_path)
    settings = presentation_options(report, presentation, numeric, theme)
    result_edition = 'result_sections' in settings
    sidecar = settings.get('claim_index') == 'sidecar'
    review = validate_review_records(report, presentation)
    checks = []

    def record(identity, passed, reason):
        checks.append({'id': identity, 'status': 'passed' if passed else 'failed', 'reason': reason})

    renderer = request['renderer']
    if not isinstance(renderer, dict) or renderer.get('kind') not in {'standard', 'custom'}:
        raise ValueError('Renderer kind must be standard or custom')
    custom = renderer['kind'] == 'custom'
    if (custom and 'snapshot_manifest' in request) or (not custom and 'standard_companion' in request):
        raise ValueError('Custom editions use standard_companion; standard editions use snapshot_manifest')
    if custom:
        require_keys(renderer, {'kind', 'entrypoint', 'dependencies', 'configurations'},
                     {'kind', 'entrypoint', 'dependencies', 'configurations'}, 'custom renderer')
        descriptor(renderer['entrypoint'])
        for field in ['dependencies', 'configurations']:
            if not isinstance(renderer[field], list):
                raise ValueError('Custom renderer '+field+' must be a list of hashed artifacts')
        for dependency in renderer['dependencies']:
            descriptor(dependency)
        configurations = {descriptor(value) for value in renderer['configurations']}
        if config not in configurations:
            raise ValueError('Custom renderer configurations must include the checked presentation')
        if theme_path and theme_path not in configurations:
            raise ValueError('Custom renderer configurations must include the checked theme override')
    else:
        require_keys(renderer, {'kind'}, {'kind'}, 'standard renderer')

    document = ReaderHTML(reader.read_text(encoding='utf-8-sig'))
    audit = read_json(audit_path)
    trace = audit.get('presentation', {})
    audit_base = audit.get('ledger_base')
    # The standard exporter records the resolved base. Compare paths without
    # opening or resolving an arbitrary directory supplied by the audit.
    binding = (isinstance(audit_base, str) and Path(audit_base) == ledger.parent
               and audit.get('ledger') == report and trace.get('presentation') == presentation
               and trace.get('theme') == theme and audit.get('numerical_checks') == numeric)
    record('audit_binding', binding, 'Audit must bind the same ledger, evidence base, presentation, effective theme and current numerical checks')
    if sidecar:
        record('reader_index_binding', audit.get('reader_index') == reader_index(report, settings, numeric, presentation),
               'The grouped evidence IDs resolve to exactly the checked claims, sources, figures and tables')
    if not custom:
        record('standard_renderer', trace.get('renderer') == 'whitepaper-v1', 'Standard companion uses the existing whitepaper renderer')

    manifests = [n for n in document.nodes if n['tag'] == 'meta' and n['attrs'].get('name') == 'wireless-source-manifest']
    manifest_ok = len(manifests) == 1
    if manifest_ok:
        from common import parse_json
        try:
            manifest_entries = parse_json(manifests[0]['attrs'].get('content', ''))
            manifest_ok = isinstance(manifest_entries, list) and bool(manifest_entries)
            found = {}
            for entry in manifest_entries:
                require_keys(entry, {'path', 'sha256'}, {'path', 'sha256'}, 'reader source entry')
                path = local_path(entry['path'], reader.parent)
                if path in found and found[path] != entry['sha256']:
                    raise ValueError('Conflicting reader source hashes')
                found[path] = entry['sha256']
                if not path.is_file() or sha256(path) != entry['sha256']:
                    raise ValueError('Changed protected reader source')
                observed.setdefault(path, entry['sha256'])
            manifest_ok = manifest_ok and found.get(audit_path) == request['audit']['sha256']
        except (ValueError, TypeError, KeyError, OSError):
            manifest_ok = False
    record('source_manifest', manifest_ok, 'One local source manifest must bind existing resource bytes and the checked audit hash')
    linked = False
    for node in document.nodes:
        if node['tag'] == 'a' and document.exposed(node):
            href = node['attrs'].get('href', '')
            try:
                if urlsplit(href).path and local_path(href, reader.parent) == audit_path:
                    linked = True
            except ValueError:
                pass
    record('audit_link', linked, 'The reader must expose a local link to the checked audit sidecar')
    if sidecar:
        record('print_companion', print_companion_matches(document, audit_path.name),
               'The marked printable companion label must be the checked audit filename in plain text')
    record('offline_structure', not document.errors and all(n['attrs'].get('src', '').startswith('data:image/')
           for n in document.nodes if n['tag'] == 'img'), 'No active resource elements or nonembedded images; URLs are never fetched')

    items = [item for key in ['phenomena', 'findings'] for item in report[key]]
    figures = {figure['id']: figure for item in items for figure in item['figures'] if 'id' in figure}
    expected = {'items': {item['id'] for item in items}, 'claims': {claim['id'] for claim in numeric.get('claims', [])},
                'figures': set(figures), 'tables': {table['logical_id'] for table in settings['tables']},
                'readings': set(settings['readings'])}
    names = {'items': 'item', 'claims': 'claim', 'figures': 'figure', 'tables': 'table', 'readings': 'reading'}
    if result_edition:
        del expected['items']
        del names['items']
        expected.update(sections={section['id'] for section in settings['result_sections']},
                        claims=set() if sidecar else set(settings['claim_ids']),
                        figures={figure['id'] for section in settings['result_sections'] for figure in section['figures']})
        names['sections'] = 'section'
    marked = {}
    coverage = {}
    for category, name in names.items():
        nodes = defaultdict(list)
        for node in document.nodes:
            identity = node['attrs'].get('data-reader-'+name)
            if identity is not None and document.exposed(node) and normalized(document.text(node) or node['attrs'].get('alt', '')):
                if category == 'tables' and node['tag'] != 'table':
                    continue
                if category == 'figures' and node['tag'] not in {'figure', 'img'}:
                    continue
                nodes[identity].append(node)
        marked[category] = nodes
        missing, unknown = expected[category] - nodes.keys(), nodes.keys() - expected[category]
        coverage[category] = {'status': 'failed' if missing or unknown else 'passed',
                              'expected': sorted(expected[category]), 'found': sorted(nodes),
                              'missing': sorted(missing), 'unknown': sorted(unknown)}
        record(category+'_coverage', not missing and not unknown, 'Declared visible '+category+' markers match the checked edition')

    figure_bytes_ok = True
    for identity, nodes in marked['figures'].items():
        if identity not in figures:
            continue
        wanted = figures[identity]['sha256']
        for node in nodes:
            images = ([node] if node['tag'] == 'img' else []) + [n for n in document.descendants(node) if n['tag'] == 'img' and document.exposed(n)]
            hashes = []
            for image in images:
                src = image['attrs'].get('src', '')
                try:
                    header, payload = src.split(',', 1)
                    if not header.startswith('data:image/') or not header.endswith(';base64'):
                        raise ValueError('Use base64 embedded figure bytes')
                    hashes.append(hashlib.sha256(base64.b64decode(payload, validate=True)).hexdigest())
                except (ValueError, TypeError):
                    pass
            if wanted not in hashes or (result_edition and (len(images) != 1 or len(nodes) != 1)):
                figure_bytes_ok = False
    record('figure_bytes', figure_bytes_ok, 'Each marked figure contains the exact hashed ledger image bytes')

    label = labels(report, presentation)
    references = {key: label[key.split(':', 1)[0]]+' '+str(number) for key, number in settings['reference_numbers'].items()}
    display = Writer(reader, 'html', report['title'], report['language'], theme, references).display_text
    # Check authored table values against the already validated/rounded
    # presentation model, not against the report's self-declared coverage IDs.
    table_values_ok = True
    ids = defaultdict(list)
    for node in document.nodes:
        if node['attrs'].get('id'):
            ids[node['attrs']['id']].append(node)

    def claim_target_exists(claim):
        targets = ids.get(anchor('claim', claim), [])
        if len(targets) != 1 or not document.exposed(targets[0]):
            return False
        parent = targets[0]
        while parent is not None:
            if 'data-reader-claim' in parent['attrs']:
                return parent['attrs']['data-reader-claim'] == claim
            parent = parent['parent']
        return False

    if result_edition:
        record('result_sections', result_sections_match(document, settings, report, ledger.parent, reader, display, label),
               'The report header, result sections and table captions and notes match the authored reader edition')
    if sidecar:
        claim_prefix = '#'+anchor('claim', '')
        stale_links = any(node['tag'] == 'a' and document.exposed(node)
                          and (node['attrs'].get('href') or '').startswith(claim_prefix) for node in document.nodes)
        record('sidecar_claim_links', not stale_links, 'Sidecar reports have no visible links to omitted claim targets')
    elif result_edition:
        expected_claims = {claim['id']: claim for claim in numeric.get('claims', [])}
        claims_ok = True
        for identity in settings['claim_ids']:
            claim_nodes = marked['claims'].get(identity, [])
            if len(claim_nodes) != 1 or not claim_target_exists(identity):
                claims_ok = False
                continue
            values = [node for node in document.descendants(claim_nodes[0])
                      if node['attrs'].get('data-reader-claim-value') == identity and document.exposed(node)]
            if len(values) != 1 or normalized(document.text(values[0])) != normalized(claim_text(expected_claims[identity], label)):
                claims_ok = False
        record('result_claim_values', claims_ok, 'Each selected numerical claim has one visible value and claim target')

    def remaining_text(node, omitted):
        if any(node is other for other in omitted) or not document.exposed(node):
            return ''
        return ' '.join(child if isinstance(child, str) else remaining_text(child, omitted)
                        for child in node['children'])

    expected_parts = defaultdict(list)
    for table in settings['tables']:
        expected_parts[table['logical_id']].append(table)
    for identity, parts in expected_parts.items():
        actual_parts = marked['tables'].get(identity, [])
        if len(actual_parts) != len(parts):
            table_values_ok = False
            continue
        for actual, expected_table in zip(actual_parts, parts):
            def belongs(node):
                parent = node['parent']
                while parent is not None and parent['tag'] != 'table':
                    parent = parent['parent']
                return parent is actual
            rows = [node for node in document.descendants(actual) if node['tag'] == 'tr' and belongs(node) and document.exposed(node)]
            if len(rows) != len(expected_table['rows'])+1:
                table_values_ok = False
                continue
            def cells(row):
                return [node for node in row['children'] if isinstance(node, dict) and node['tag'] in {'th', 'td'} and document.exposed(node)]
            headers = [column['label']+(' ('+column['unit']+')' if column.get('unit') else '') for column in expected_table['columns']]
            if [normalized(document.text(node)) for node in cells(rows[0])] != [normalized(display(header)) for header in headers]:
                table_values_ok = False
            for row, expected_row in zip(rows[1:], expected_table['rows']):
                actual_cells = cells(row)
                if len(actual_cells) != len(expected_row):
                    table_values_ok = False
                    continue
                for actual_cell, expected_cell in zip(actual_cells, expected_row):
                    descendants = [actual_cell, *document.descendants(actual_cell)]
                    values = [node for node in descendants if 'data-reader-cell' in node['attrs'] and document.exposed(node)]
                    if expected_cell.get('claim_id'):
                        claim = expected_cell['claim_id']
                        matching_value = (len(values) == 1 and values[0]['attrs']['data-reader-cell'] == claim
                                          and normalized(document.text(values[0])) == normalized(display(expected_cell['text'])))
                        links = [node for node in descendants if node['tag'] == 'a' and document.exposed(node)]
                        matching_link = (not links if sidecar else
                                         len(links) == 1 and links[0]['attrs'].get('href') == '#'+anchor('claim', claim)
                                         and normalized(document.text(links[0])) in {claim, '['+claim+']'}
                                         and claim_target_exists(claim))
                        extra_text = normalized(remaining_text(actual_cell, [*values, *links]))
                        if not matching_value or not matching_link or extra_text:
                            table_values_ok = False
                    elif values or normalized(document.text(actual_cell)) != normalized(display(expected_cell['text'])):
                        table_values_ok = False
    record('table_values', table_values_ok, 'Marked logical table parts retain columns, rows, rounded cell values and claim identities' if sidecar else
           'Marked logical table parts retain columns, rows, rounded cell values and their claim links')
    readings_ok = all((any(normalized(document.text(node)) == normalized(display(reading)) for node in marked['readings'].get(key, []))
                       or normalized(' '.join(document.text(node) for node in marked['readings'].get(key, []))) == normalized(display(reading)))
                      for key, reading in settings['readings'].items())
    record('reading_text', readings_ok, 'Displayed marked readings match the reviewed presentation; their scientific adequacy requires review')

    portability = {'status': 'not_checked', 'custom_layout_reexport': 'unsupported' if custom else 'not_applicable',
                   'reason': 'No verified snapshot supplied; this check does not execute re-export code'}

    def verify_package(manifest_path, companion_audit):
        package = manifest_path.parent
        manifest = read_json(manifest_path)
        if manifest.get('schema_version') != 1 or manifest.get('source_ledger', {}).get('sha256') != request['ledger']['sha256']:
            raise ValueError('Snapshot must originate from this exact source ledger')
        edition = manifest.get('source_reader_edition', {})
        if (edition.get('status') != 'matched' or edition.get('audit_sha256') != sha256(companion_audit)
                or edition.get('settings_sha256') != settings_digest(presentation, theme)):
            raise ValueError('Snapshot must bind the checked standard companion edition')
        entries = manifest.get('runtime_resources', []) + manifest.get('artifacts', []) + manifest.get('explicit_configuration', [])
        archived = manifest.get('archived_ledger', {})
        entries = entries + [{'snapshot_path': archived.get('path'), 'sha256': archived.get('sha256')}]
        resources = {}
        for entry in entries:
            relative = entry.get('snapshot_path')
            if not isinstance(relative, str) or not relative:
                raise ValueError('Snapshot resource needs a relative path')
            path = (package/relative).resolve()
            if path == package or package not in path.parents:
                raise ValueError('Snapshot resource escapes the package')
            digest = entry.get('sha256')
            if not path.is_file() or sha256(path) != digest or (path in resources and resources[path] != digest):
                raise ValueError('Missing, changed or conflicting snapshot resource: '+relative)
            resources[path] = digest
            observed.setdefault(path, digest)
        entry = manifest.get('portable_reexport', {}).get('entrypoint')
        if entry != 'reexport.py' or (package/entry).resolve() not in resources or (package/'skill/tools/write_report.py').resolve() not in resources:
            raise ValueError('Verified snapshot must include standard renderer and portable entrypoint')
        archived_report = read_json(package/archived['path'])
        validate_evidence(archived_report, package)
        # Compare meaning as well as self-declared package hashes. Only the
        # schema-declared path rewrites performed by snapshot_report are allowed.
        from snapshot_report import _references
        expected_report = copy.deepcopy(report)
        originals = {pointer: artifact for pointer, _, artifact in _references(report)}
        copies = {pointer: artifact for pointer, _, artifact in _references(expected_report)}
        bindings = manifest.get('artifacts', [])
        if len(bindings) != len(originals) or {entry.get('pointer') for entry in bindings} != originals.keys():
            raise ValueError('Snapshot artifact mapping must cover the original ledger references exactly')
        rewrites = {}
        for entry in bindings:
            original = originals[entry['pointer']]
            if entry.get('original_path') != original['path'] or entry.get('sha256') != original['sha256']:
                raise ValueError('Snapshot reference disagrees with its original ledger artifact')
            copied = copies[entry['pointer']]
            copied['path'] = entry['snapshot_path']
            if original['path'] in rewrites and rewrites[original['path']] != copied['path']:
                raise ValueError('Snapshot contains ambiguous path rewrites')
            rewrites[original['path']] = copied['path']
        for section in ['phenomena', 'findings']:
            for item in expected_report[section]:
                validation = item.get('validation', {})
                if validation.get('result_path') in rewrites:
                    validation['result_path'] = rewrites[validation['result_path']]
        if archived_report != expected_report:
            raise ValueError('Archived ledger meaning changed beyond declared artifact path rewrites')
        configs = manifest.get('explicit_configuration', [])
        configurations = {entry.get('usage'): entry for entry in configs}
        if len(configurations) != len(configs) or set(configurations) != ({'presentation', 'theme'} if theme_path else {'presentation'}):
            raise ValueError('Snapshot must retain the exact explicit reader configuration set')
        if configurations['presentation']['sha256'] != request['presentation']['sha256'] or (theme_path and configurations['theme']['sha256'] != request['theme']['sha256']):
            raise ValueError('Snapshot configuration bytes differ from this edition')

    package_failed = False
    if custom and 'standard_companion' in request:
        companion = request['standard_companion']
        require_keys(companion, {'reader', 'audit', 'snapshot_manifest'}, {'reader', 'audit', 'snapshot_manifest'}, 'standard companion')
        # Recheck the companion through the same contract; never trust a label.
        companion_request = {key: request[key] for key in ['schema_version', 'ledger', 'presentation']}
        companion_request.update(reader=companion['reader'], audit=companion['audit'], renderer={'kind': 'standard'})
        if 'theme' in request:
            companion_request['theme'] = request['theme']
        companion_result = check(companion_request, base)
        observed.update({Path(path): digest for path, digest in companion_result['input_hashes'].items()})
        try:
            if companion_result['status'] != 'passed':
                raise ValueError('Standard companion fails the shared edition checks')
            verify_package(descriptor(companion['snapshot_manifest']), descriptor(companion['audit']))
            portability.update(status='package_verified_not_executed', reason='Standard companion snapshot bytes and source edition match; custom layout remains an additional edition')
            record('standard_companion', True, portability['reason'])
        except (ValueError, KeyError, TypeError, OSError) as exc:
            package_failed = True
            record('standard_companion', False, str(exc))
    elif not custom and 'snapshot_manifest' in request:
        try:
            verify_package(descriptor(request['snapshot_manifest']), audit_path)
            portability.update(status='package_verified_not_executed', reason='Snapshot resource hashes and source edition checked; portable code was not executed')
            record('snapshot', True, portability['reason'])
        except (ValueError, KeyError, TypeError, OSError) as exc:
            package_failed = True
            record('snapshot', False, str(exc))
    if package_failed:
        portability['status'] = 'failed'

    for path in protected_artifacts(report, ledger.parent, ledger):
        path = Path(path).resolve()
        if path.is_file():
            observed.setdefault(path, sha256(path))
    unchanged = all(path.is_file() and sha256(path) == digest for path, digest in observed.items())
    record('inputs_unchanged', unchanged, 'All observed input resources retain their checked bytes')
    failed = any(check['status'] == 'failed' for check in checks)
    status = 'failed' if failed else ('partial' if custom and portability['status'] == 'not_checked' else 'passed')
    return {'schema_version': 1, 'status': status, 'reader': str(reader), 'checks': checks, 'coverage': coverage,
            'review_cues': review_cues(report, presentation), 'review_records': review, 'portability': portability,
            'semantic_truth_verified_by_software': False, 'visual_review': 'not_checked', 'renderer_code_executed': False,
            'scope': 'Declared structural coverage, image bytes and edition/resource binding only; unmarked prose, CSS visibility, scientific interpretation and PDF layout require separate review.',
            'input_hashes': {str(path): digest for path, digest in observed.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    request_path = Path(args.request).resolve()
    request = read_json(request_path)
    # Protect direct descriptors before any output, including a failed check.
    def declared_paths(value):
        if isinstance(value, dict):
            if isinstance(value.get('path'), str):
                yield (request_path.parent/value['path']).resolve()
            for child in value.values():
                yield from declared_paths(child)
        elif isinstance(value, list):
            for child in value:
                yield from declared_paths(child)
    protected = [request_path, *declared_paths(request)]
    # Protect source-manifest files even when a later edition check fails.
    if isinstance(request.get('reader'), dict) and isinstance(request['reader'].get('path'), str):
        reader = (request_path.parent/request['reader']['path']).resolve()
        if reader.is_file():
            document = ReaderHTML(reader.read_text(encoding='utf-8-sig'))
            from common import parse_json
            for node in document.nodes:
                if node['tag'] == 'meta' and node['attrs'].get('name') == 'wireless-source-manifest':
                    try:
                        entries = parse_json(node['attrs'].get('content', ''))
                        for entry in entries if isinstance(entries, list) else []:
                            if isinstance(entry, dict) and isinstance(entry.get('path'), str):
                                protected.append(local_path(entry['path'], reader.parent))
                    except (ValueError, TypeError):
                        pass
    if isinstance(request.get('ledger'), dict) and isinstance(request['ledger'].get('path'), str):
        ledger = (request_path.parent/request['ledger']['path']).resolve()
        if ledger.is_file():
            protected.extend(protected_artifacts(read_json(ledger), ledger.parent, ledger))
    output = ensure_output_safe(args.output, protected, '.json')
    snapshot_descriptors = [request['snapshot_manifest']] if 'snapshot_manifest' in request else []
    companion = request.get('standard_companion', {})
    if isinstance(companion, dict) and 'snapshot_manifest' in companion:
        snapshot_descriptors.append(companion['snapshot_manifest'])
    for entry in snapshot_descriptors:
        if isinstance(entry, dict) and isinstance(entry.get('path'), str):
            package = (request_path.parent/entry['path']).resolve().parent
            if output == package or package in output.parents:
                raise ValueError('Reader-check outputs must stay outside frozen packages')
    if output.exists():
        raise ValueError('Use a fresh reader-check output path')
    try:
        result = check(request, request_path.parent)
    except (ValueError, TypeError, KeyError, OSError) as exc:
        result = {'schema_version': 1, 'status': 'failed', 'error': str(exc),
                  'semantic_truth_verified_by_software': False, 'visual_review': 'not_checked', 'renderer_code_executed': False}
    protected.extend(result.get('input_hashes', {}).keys())
    write_json(output, result, inputs=protected)
    raise SystemExit({'passed': 0, 'partial': 2, 'failed': 1}[result['status']])


if __name__ == '__main__':
    main()
