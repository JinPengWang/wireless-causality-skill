"""Review-record structure and advisory cues; no real wireless captures."""
import copy
import tempfile
import unittest
from pathlib import Path

from evidence_model import validate_evidence
from test_report_design import fixture
from review_records import validate_review_records, review_cues


def review_record(target=None):
    return {
        'id': 'R1', 'target': target or {'kind': 'item', 'id': 'P1'},
        'evidence': [{'item_id': 'P1', 'evidence_index': 0}],
        'inspected_scope': 'Synthetic three-run values in /values; no causal effect claimed.',
        'verdict': 'consistent', 'support_assessment': 'supports',
        'note': 'The cited values cover the declared descriptive scope.'
    }


class ReviewRecordIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.report = fixture(self.root)

    def validate(self):
        return validate_evidence(self.report, self.root)

    def test_missing_review_target_is_rejected(self):
        self.report['claim_review']['records'] = [review_record({'kind': 'item', 'id': 'absent'})]
        with self.assertRaisesRegex(ValueError, 'target'):
            self.validate()

    def test_review_cannot_cite_an_absent_evidence_entry(self):
        record = review_record()
        record['evidence'][0]['evidence_index'] = 9
        self.report['claim_review']['records'] = [record]
        with self.assertRaisesRegex(ValueError, 'evidence'):
            self.validate()

    def test_unfinished_review_record_cannot_be_called_passed(self):
        record = review_record()
        record['verdict'] = 'not_checked'
        record['evidence'] = []
        self.report['claim_review']['records'] = [record]
        with self.assertRaisesRegex(ValueError, 'passed'):
            self.validate()

    def test_record_needing_revision_cannot_be_called_passed(self):
        record = review_record()
        record['verdict'] = 'needs_revision'
        self.report['claim_review']['records'] = [record]
        with self.assertRaisesRegex(ValueError, 'passed'):
            self.validate()

    def test_legacy_ledger_remains_valid_without_records(self):
        self.assertIs(self.validate(), self.report)

    def test_completed_record_is_retained_without_semantic_certification(self):
        record = review_record()
        self.report['claim_review']['records'] = [record]
        self.assertIs(self.validate(), self.report)
        self.assertEqual(self.report['claim_review']['records'], [record])

    def test_partial_review_can_record_a_supported_subset_and_a_remaining_gap(self):
        record = review_record()
        record['support_assessment'] = 'partial'
        self.report['claim_review'].update(status='partial', records=[record])
        self.assertIs(self.validate(), self.report)

    def test_honest_unsupported_candidate_does_not_fail_a_completed_review(self):
        record = review_record()
        record['support_assessment'] = 'not_supported'
        record['note'] = 'The report explicitly retains the unsupported explanation as unresolved.'
        self.report['claim_review']['records'] = [record]
        self.assertIs(self.validate(), self.report)

    def test_review_without_an_identified_reviewer_is_not_accepted_as_completed(self):
        self.report['claim_review'].update(status='partial', reviewer=None, records=[review_record()])
        with self.assertRaisesRegex(ValueError, 'reviewer'):
            self.validate()

    def test_boolean_is_not_an_evidence_index(self):
        record = review_record()
        record['evidence'][0]['evidence_index'] = False
        self.report['claim_review']['records'] = [record]
        with self.assertRaisesRegex(ValueError, 'evidence'):
            self.validate()

    def test_duplicate_review_record_ids_are_rejected(self):
        self.report['claim_review']['records'] = [review_record(), review_record()]
        with self.assertRaisesRegex(ValueError, 'distinct'):
            self.validate()

    def test_figure_review_resolves_the_actual_owner(self):
        figure = self.root/'synthetic.svg'
        figure.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding='utf-8')
        from common import sha256
        self.report['phenomena'][0]['figures'] = [
            {'id': 'rate_trace', 'path': figure.name, 'sha256': sha256(figure), 'caption': 'Synthetic rates'}]
        self.report['claim_review']['records'] = [review_record({'kind': 'figure', 'id': 'rate_trace'})]
        result = validate_review_records(self.report)
        self.assertEqual(result['records'][0]['location_status'], 'verified_reference')
        self.assertFalse(result['semantic_truth_verified_by_software'])
        self.report['claim_review']['records'][0]['target']['id'] = 'absent_trace'
        with self.assertRaisesRegex(ValueError, 'figure'):
            validate_review_records(self.report)

    def test_table_target_is_explicitly_deferred_then_checked_against_presentation(self):
        self.report['claim_review']['records'] = [review_record({'kind': 'table', 'id': 'T1', 'owner': 'P1'})]
        result = validate_review_records(self.report)
        self.assertEqual(result['deferred_table_targets'], ['R1'])
        self.assertEqual(result['records'][0]['location_status'], 'presentation_required')
        with self.assertRaisesRegex(ValueError, 'table'):
            validate_review_records(self.report, {'tables': []})
        result = validate_review_records(self.report, {'tables': [{'id': 'T1', 'owner': 'P1'}]})
        self.assertEqual(result['deferred_table_targets'], [])

    def test_table_owner_must_match_not_only_the_table_id(self):
        self.report['claim_review']['records'] = [review_record({'kind': 'table', 'id': 'T1', 'owner': 'P1'})]
        with self.assertRaisesRegex(ValueError, 'owner'):
            validate_review_records(self.report, {'tables': [{'id': 'T1', 'owner': 'P2'}]})

    def test_non_string_evidence_identity_produces_a_contract_error(self):
        record = review_record()
        record['evidence'][0]['item_id'] = ['P1']
        self.report['claim_review']['records'] = [record]
        with self.assertRaises(ValueError):
            validate_review_records(self.report)

    def test_non_string_verdict_produces_a_contract_error(self):
        record = review_record()
        record['verdict'] = ['consistent']
        self.report['claim_review']['records'] = [record]
        with self.assertRaises(ValueError):
            validate_review_records(self.report)

    def test_shared_evidence_and_readings_are_advisory_not_semantic_failures(self):
        item = self.report['phenomena'][0]
        candidates = []
        for identity in ['H1', 'H2']:
            candidate = copy.deepcopy(item)
            candidate.update(id=identity, status='candidate', explains=['P1'], priority=len(candidates)+1,
                             priority_reason='A shared background phenomenon warrants inspection.',
                             mechanism='A plausible but unvalidated mechanism', support='Background only',
                             counterevidence='Another mechanism remains possible', next_test='Inspect a distinguishing measurement',
                             claim_type='mechanism_candidate', prediction='A controlled repetition changes the outcome',
                             strongest_alternative='A hidden common input')
            candidates.append(candidate)
        self.report['findings'] = candidates
        self.assertIs(self.validate(), self.report)
        cues = review_cues(self.report, {'readings': {'figure:A': 'Shared method.', 'figure:B': 'Shared method.'}})
        self.assertEqual({cue['code'] for cue in cues},
                         {'shared_candidate_evidence', 'repeated_priority_reason', 'repeated_visual_reading'})
        self.assertTrue(all(cue['severity'] == 'advisory' for cue in cues))

    def test_no_records_has_no_implied_semantic_acceptance(self):
        result = validate_review_records(self.report)
        self.assertEqual(result['status'], 'not_recorded')
        self.assertFalse(result['semantic_truth_verified_by_software'])


if __name__ == '__main__':
    unittest.main()
