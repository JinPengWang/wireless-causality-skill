"""Render a selected result view while retaining the complete ledger in the audit."""
from pathlib import Path

from report_design import number_text
from report_labels import result_evidence_label
from report_writer import anchor


def claim_text(check, label):
    status = label.get('status_'+check['status'], check['status'])
    if 'asserted_value' in check:
        return f"{number_text(check['asserted_value'], 12)} {check['unit']} · {status}"
    return status


def section_items(report):
    return {item['id']: item for group in ('phenomena', 'findings') for item in report[group]}


def evidence_description(evidence):
    locator = evidence['locator']
    kind = locator['type']
    if kind == 'json_pointer':
        return locator['pointer'] or 'JSON root'
    if kind == 'line_range':
        return f"L{locator['start']}–{locator['end']}"
    if kind in {'table_cell', 'table_rows'}:
        rows = [locator['row']] if kind == 'table_cell' else locator['rows']
        where = f"{locator['field']} [{', '.join(map(str, rows))}]"
        return f"{locator['sheet']} · {where}" if locator.get('sheet') else where
    if kind == 'description':
        return locator['text']
    return ''


def evidence_reference(items, ref, base):
    item_id, index = ref['item_id'], ref['evidence_index']
    entry = items[item_id]['evidence'][index]
    title = entry.get('supports') or Path(entry['path']).name
    location = evidence_description(entry)
    return f'{item_id}/{index+1}', base/entry['path'], f'{title} · {location}' if location else title


def reader_index(report, settings, checks, presentation):
    """Index the validated section selections into the full audit document."""
    item_paths = {item['id']: f'/ledger/{group}/{i}' for group in ('phenomena', 'findings')
                  for i, item in enumerate(report[group])}
    figure_paths = {figure['id']: f"{item_paths[item['id']]}/figures/{i}"
                    for item in section_items(report).values() for i, figure in enumerate(item['figures'])
                    if 'id' in figure}
    table_paths = {table['id']: f'/presentation/presentation/tables/{i}'
                   for i, table in enumerate(presentation.get('tables', []))}
    claim_paths = {claim['id']: f'/ledger/numeric_claims/claims/{i}'
                   for i, claim in enumerate(report.get('numeric_claims', {}).get('claims', []))}
    check_paths = {claim['id']: f'/numerical_checks/claims/{i}'
                   for i, claim in enumerate(checks.get('claims', []))}
    sections = {}
    for section in settings['result_sections']:
        claims = {key: {'claim': claim_paths[key], 'check': check_paths[key]} for key in section['claim_ids']}
        sources = {}
        for ref in section['evidence']:
            item_id, index = ref['item_id'], ref['evidence_index']
            sources[f'{item_id}/{index+1}'] = f'{item_paths[item_id]}/evidence/{index}'
        figures = {figure['id']: figure_paths[figure['id']] for figure in section['figures']}
        tables = {table['logical_id']: table_paths[table['logical_id']] for table in section['tables']}
        sections[section['id']] = {'claims': claims, 'evidence': sources, 'figures': figures, 'tables': tables}
    return {'sections': sections}


def render_results(writer, report, settings, checks, label, base, audit_path):
    writer.container('header', 'report-header')
    writer.heading(1, report.get('title', label['title']))
    writer.paragraph(report['question'], 'lead', reader=('section-field', 'question'))
    writer.container('header', 'report-header', False)
    if settings['summary'].strip():
        writer.heading(2, label['summary'], 'summary')
        writer.paragraph(settings['summary'], 'summary', reader=('section-field', 'summary'))
    writer.heading(2, label['scope'], 'scope')
    writer.paragraph(report['scope'], 'meta', reader=('section-field', 'scope'))
    writer.paragraph(report['limitations'], 'caveat', reader=('section-field', 'scope-limit'))
    if report['analysis_status'] != 'completed':
        writer.field(label['analysis_status'], label.get('status_'+report['analysis_status'], report['analysis_status']))

    sidecar = settings['claim_index'] == 'sidecar'
    items = section_items(report) if not sidecar else {}
    audit_link = [(audit_path.name, writer.relative(audit_path))]
    sections = settings['result_sections']
    writer.heading(2, label['results'], 'results')
    if not sections:
        writer.paragraph(label['no_items'])
    for section in sections:
        identity = section['id']
        writer.container('section', 'result-section', reader=('section', identity))
        writer.heading(3, section['title'], anchor('result', identity))
        writer.paragraph(section['result'], 'lead', reader=('section-field', 'result'))
        for figure in section['figures']:
            key = 'figure:'+figure['id']
            writer.figure(base/figure['path'], figure['caption'], figure['number'], label['figure'],
                          identity=figure['id'])
            writer.paragraph(settings['readings'][key], 'visual-reading', reader=('reading', key))
        for table in section['tables']:
            writer.presentation_table(table, label, settings['readings'], tracked=True, claim_links=not sidecar,
                                      track_note=True)
        for key, heading in (('limitations', 'limitations'), ('next_step', 'next_test')):
            if key in section:
                writer.paragraph(label[heading], 'meta')
                writer.paragraph(section[key], 'caveat' if key == 'limitations' else None,
                                 reader=('section-field', key))
        if sidecar:
            last = section is sections[-1]
            if last:
                writer.container('div', 'result-evidence-footer')
            writer.paragraph(result_evidence_label(identity, label), 'meta result-evidence-id',
                             reader=('section-field', 'evidence_id'))
            if last:
                writer.references(label['evidence_index'], audit_link, print_plain=True)
                writer.container('div', 'result-evidence-footer', False)
        else:
            for ref in section['evidence']:
                key, source, description = evidence_reference(items, ref, base)
                writer.container('div', 'result-source', reader=('evidence', key))
                writer.references(label['source'], [(description, writer.relative(source))])
                writer.container('div', 'result-source', False)
            if section['claim_ids']:
                writer.references(label['numerical_claims'],
                                  [(key, '#'+anchor('claim', key)) for key in section['claim_ids']])
        writer.container('section', 'result-section', False)

    if sidecar:
        if not sections:
            writer.references(label['evidence_index'], audit_link, print_plain=True)
        return
    writer.heading(2, label['evidence_index'], 'appendix')
    writer.references(label['full_audit'], audit_link)
    authored_claims = {claim['id']: claim for claim in report.get('numeric_claims', {}).get('claims', [])}
    verified_claims = {claim['id']: (index, claim) for index, claim in enumerate(checks.get('claims', []))}
    for identity in settings['claim_ids']:
        index, claim = verified_claims[identity]
        writer.container('article', 'reader-claim', reader=('claim', identity))
        writer.heading(3, identity, anchor('claim', identity))
        writer.paragraph(authored_claims[identity]['statement'])
        writer.paragraph(claim_text(claim, label), 'meta', reader=('claim-value', identity))
        writer.references(label['audit_link'], [('/numerical_checks/claims/'+str(index), writer.relative(audit_path))])
        writer.container('article', 'reader-claim', False)
