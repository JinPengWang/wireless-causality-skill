"""Render a selected result view while retaining the complete ledger in the audit."""
from pathlib import Path

from report_design import number_text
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


def render_results(writer, report, settings, checks, label, base, audit_path):
    writer.container('header', 'report-header')
    writer.heading(1, report.get('title', label['title']))
    writer.paragraph(report['question'], 'lead')
    writer.container('header', 'report-header', False)
    if settings['summary'].strip():
        writer.heading(2, label['summary'], 'summary')
        writer.paragraph(settings['summary'], 'summary', reader=('section-field', 'summary'))
    writer.heading(2, label['scope'], 'scope')
    writer.paragraph(report['scope'], 'meta', reader=('section-field', 'scope'))
    writer.paragraph(report['limitations'], 'caveat', reader=('section-field', 'scope-limit'))
    if report['analysis_status'] != 'completed':
        writer.field(label['analysis_status'], label.get('status_'+report['analysis_status'], report['analysis_status']))

    items = section_items(report)
    writer.heading(2, label['results'], 'results')
    if not settings['result_sections']:
        writer.paragraph(label['no_items'])
    for section in settings['result_sections']:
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
            writer.presentation_table(table, label, settings['readings'], tracked=True)
        for key, heading in (('limitations', 'limitations'), ('next_step', 'next_test')):
            if key in section:
                writer.paragraph(label[heading], 'meta')
                writer.paragraph(section[key], 'caveat' if key == 'limitations' else None,
                                 reader=('section-field', key))
        for ref in section['evidence']:
            key, source, description = evidence_reference(items, ref, base)
            writer.container('div', 'result-source', reader=('evidence', key))
            writer.references(label['source'], [(description, writer.relative(source))])
            writer.container('div', 'result-source', False)
        if section['claim_ids']:
            writer.references(label['numerical_claims'],
                              [(key, '#'+anchor('claim', key)) for key in section['claim_ids']])
        writer.container('section', 'result-section', False)

    writer.heading(2, label['evidence_index'], 'appendix')
    writer.references(label['full_audit'], [(audit_path.name, writer.relative(audit_path))])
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
