"""Validate optional substantive-review records and suggest limited review cues.

Record structure and declared review state can be checked mechanically. These
functions do not decide whether evidence or a figure supports a scientific claim.
"""
import json
import re
from collections import defaultdict


VERDICTS = {'consistent', 'needs_revision', 'not_checked'}
SUPPORT = {'supports', 'partial', 'not_supported', 'not_assessable'}


def _text(value, label):
    if not isinstance(value, str) or not value.strip() or value.strip().startswith(('REPLACE_', 'TODO', 'TBD')):
        raise ValueError('Supply a resolved nonempty ' + label)
    return value


def validate_review_records(report, presentation=None):
    """Validate declared references, not semantics; old ledgers need no records.

Tables live in presentation rather than the evidence ledger. Without that
configuration their IDs remain explicitly deferred, with owner existence checked.
    """
    if presentation is not None and not isinstance(presentation, dict):
        raise ValueError('Review presentation must be an object')
    review = report.get('claim_review', {})
    records = review.get('records', [])
    if not isinstance(records, list):
        raise ValueError('claim_review.records must be a list')
    items = {item['id']: item for section in ['phenomena', 'findings'] for item in report.get(section, [])}
    figures = defaultdict(list)
    for owner, item in items.items():
        for figure in item.get('figures', []):
            if figure.get('id'):
                figures[figure['id']].append(owner)
    tables = defaultdict(list)
    if presentation is not None:
        for table in presentation.get('tables', []):
            tables[table.get('id')].append(table.get('owner'))
    seen, results, deferred = set(), [], []
    for record in records:
        if not isinstance(record, dict):
            raise ValueError('Each review record must be an object')
        identity = _text(record.get('id'), 'review record id')
        if not re.fullmatch(r'[A-Za-z0-9_-]+', identity) or identity in seen:
            raise ValueError('Review record ids must be distinct and ASCII-safe')
        seen.add(identity)
        target = record.get('target')
        if not isinstance(target, dict) or set(target) - {'kind', 'id', 'owner'}:
            raise ValueError('Review target requires kind/id and an optional owner')
        kind, target_id = target.get('kind'), target.get('id')
        _text(target_id, 'review target id')
        location = 'verified_reference'
        if kind == 'item':
            if target_id not in items or target.get('owner', target_id) != target_id:
                raise ValueError('Review target item does not exist or has a different owner')
        elif kind == 'figure':
            owners = figures.get(target_id, [])
            if len(owners) != 1 or target.get('owner', owners[0] if owners else None) != owners[0]:
                raise ValueError('Review target figure is absent, ambiguous or owned by another item')
        elif kind == 'table':
            owner = target.get('owner')
            _text(owner, 'review target table owner')
            if owner not in items:
                raise ValueError('Review target table requires an existing owner item')
            if presentation is None:
                location = 'presentation_required'
                deferred.append(identity)
            elif tables.get(target_id) != [owner]:
                raise ValueError('Review target table does not exist uniquely with its declared owner')
        else:
            raise ValueError('Review target kind must be item, figure or table')
        verdict = record.get('verdict')
        if not isinstance(verdict, str) or verdict not in VERDICTS:
            raise ValueError('Review verdict must be consistent, needs_revision or not_checked')
        if 'support_assessment' in record and (
                not isinstance(record['support_assessment'], str) or record['support_assessment'] not in SUPPORT):
            raise ValueError('Unknown review support_assessment')
        for key in ['inspected_scope', 'note']:
            _text(record.get(key), 'review ' + key)
        refs = record.get('evidence')
        if not isinstance(refs, list) or (verdict != 'not_checked' and not refs):
            raise ValueError('A completed review record needs specific evidence references')
        for ref in refs:
            if not isinstance(ref, dict) or set(ref) != {'item_id', 'evidence_index'}:
                raise ValueError('Review evidence requires item_id and evidence_index')
            _text(ref['item_id'], 'review evidence item id')
            item = items.get(ref['item_id'])
            index = ref['evidence_index']
            if item is None or type(index) is not int or not 0 <= index < len(item.get('evidence', [])):
                raise ValueError('Review evidence reference does not identify an existing entry')
        if review.get('status') == 'passed' and verdict != 'consistent':
            raise ValueError('A passed claim_review cannot contain unfinished or needs_revision records')
        if review.get('status') == 'not_checked' and verdict != 'not_checked':
            raise ValueError('A not_checked claim_review cannot contain completed review records')
        if verdict != 'not_checked':
            _text(review.get('reviewer'), 'claim review reviewer')
        results.append({'id': identity, 'target': dict(target), 'location_status': location,
                        'verdict': verdict, 'evidence_references': len(refs)})
    return {'status': 'recorded' if records else 'not_recorded', 'records': results,
            'deferred_table_targets': deferred, 'semantic_truth_verified_by_software': False}


def review_cues(report, presentation=None):
    """Suggest inspections; shared background or methods are never failures."""
    cues = []

    def duplicates(groups, code, note):
        for targets in groups.values():
            targets = sorted(set(targets))
            if len(targets) > 1:
                cues.append({'code': code, 'severity': 'advisory', 'targets': targets, 'note': note})

    def normalized(value):
        return ' '.join(value.split()).casefold() if isinstance(value, str) else ''

    evidence, reasons = defaultdict(list), defaultdict(list)
    for item in report.get('findings', []):
        target = 'item:' + item['id']
        reason = normalized(item.get('priority_reason'))
        if reason:
            reasons[reason].append(target)
        for ref in item.get('evidence', []):
            key = (ref.get('path'), ref.get('sha256'), json.dumps(ref.get('locator'), sort_keys=True))
            evidence[key].append(target)
    duplicates(evidence, 'shared_candidate_evidence',
               'Shared background evidence may be legitimate; inspect which specific part it supports for each candidate.')
    duplicates(reasons, 'repeated_priority_reason',
               'Inspect whether the identical rationale describes each candidate\'s actual support, counterevidence and actionability.')
    readings = defaultdict(list)
    if presentation is not None:
        for target, text in presentation.get('readings', {}).items():
            value = normalized(text)
            if value:
                readings[value].append(target)
    duplicates(readings, 'repeated_visual_reading',
               'Shared methods can repeat; inspect whether each displayed visual also has a specific observation or justified reference pointer.')
    return cues
