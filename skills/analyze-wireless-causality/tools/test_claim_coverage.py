"""Verification depth is disclosed without turning source-value checks into failures."""
import json
import tempfile
import unittest
from pathlib import Path

from common import sha256
from verify_claims import verify


class ClaimCoverageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='claim_depth_')
        self.root = Path(self.temp.name)
        path = self.root / 'measurements.json'
        path.write_text(json.dumps({'bytes': 300, 'seconds': 2, 'rate': 150,
                                    'runs': [100, 200], 'estimate': 7}), encoding='utf-8')
        self.artifacts = {'observed': {'path': path.name, 'sha256': sha256(path)}}

    def tearDown(self):
        self.temp.cleanup()

    def operand(self, pointer, unit='1'):
        return {'artifact': 'observed', 'locator': {'type': 'json_pointer', 'pointer': pointer},
                'unit': unit, 'unit_basis': 'Synthetic explicitly declared measurement'}

    def claim(self, identity='C1'):
        return {'id': identity, 'statement': 'Reported source result',
                'operands': {'x': self.operand('/rate')}, 'expression': 'x', 'value': 150,
                'unit': '1', 'tolerance': {'absolute': 0, 'relative': 0}}

    def run_claims(self, *claims):
        return verify({'schema_version': 1, 'artifacts': self.artifacts,
                       'claims': list(claims)}, self.root)

    def test_legacy_identity_remains_valid_and_discloses_unspecified_depth(self):
        result = self.run_claims(self.claim())
        check = result['claims'][0]
        self.assertEqual(check['status'], 'passed')
        self.assertTrue(result['all_arithmetic_checked'])
        self.assertEqual(check['verification_scope']['operation'], 'value_reference')
        self.assertEqual(check['verification_scope']['declared_level'], 'unspecified')
        self.assertFalse(check['verification_scope']['upstream_derivation_verified'])
        self.assertEqual(result['verification_coverage']['operations']['value_reference']['passed'], 1)

    def test_trivial_identity_arithmetic_does_not_count_as_recalculation(self):
        for expression in ['x + 0', '0 + (+x)', '(x * 1) / 1', 'x - (0 * 3)']:
            with self.subTest(expression=expression):
                claim = self.claim()
                claim['expression'] = expression
                claim['verification_basis'] = {'level': 'primitive_recalculation',
                                                'reason': 'Claimed numerator recomputation', 'key_claim': True}
                result = self.run_claims(claim)
                check = result['claims'][0]
                self.assertEqual(check['status'], 'passed')
                self.assertEqual(check['verification_scope']['operation'], 'value_reference')
                self.assertIn('declared_recalculation_is_value_reference', check['verification_scope']['review_flags'])
                self.assertEqual(result['verification_coverage']['key_claims']['passed_expression_recalculations'], 0)
                self.assertEqual(result['verification_coverage']['key_claims']['review_needed'], ['C1'])

    def test_primitive_formula_and_summary_are_distinct_declared_levels(self):
        first = self.claim('C1')
        first.update(operands={'size': self.operand('/bytes', 'byte'),
                               'duration': self.operand('/seconds', 's')},
                     expression='size / duration', unit='byte/s',
                     verification_basis={'level': 'primitive_recalculation',
                                         'reason': 'Observed byte count divided by observed elapsed time', 'key_claim': True})
        second = self.claim('C2')
        second.update(operands={'runs': self.operand('/runs')}, expression='mean(runs)',
                      verification_basis={'level': 'summary_recalculation',
                                          'reason': 'Equal mean of the two run results', 'key_claim': True})
        result = self.run_claims(first, second)
        self.assertEqual([r['recomputed_value'] for r in result['claims']], [150, 150])
        self.assertEqual([r['status'] for r in result['claims']], ['passed', 'passed'])
        self.assertEqual(result['verification_coverage']['operations']['expression_recalculation']['passed'], 2)
        self.assertEqual(result['verification_coverage']['declared_levels']['primitive_recalculation']['passed'], 1)
        self.assertEqual(result['verification_coverage']['declared_levels']['summary_recalculation']['passed'], 1)
        self.assertEqual(result['verification_coverage']['key_claims']['passed_expression_recalculations'], 2)
        self.assertTrue(all(not r['verification_scope']['basis_verified'] for r in result['claims']))

    def test_complex_tool_output_is_legal_without_upstream_verification_claim(self):
        claim = self.claim()
        claim['verification_basis'] = {'level': 'tool_output',
                                        'reason': 'Model result from the separately tested estimator; see analysis provenance',
                                        'key_claim': True}
        check = self.run_claims(claim)['claims'][0]
        self.assertEqual(check['status'], 'passed')
        self.assertEqual(check['verification_scope']['operation'], 'value_reference')
        self.assertFalse(check['verification_scope']['basis_verified'])
        self.assertFalse(check['verification_scope']['upstream_derivation_verified'])
        self.assertEqual(check['verification_scope']['review_flags'], [])

    def test_bad_or_unresolved_basis_fails_instead_of_silently_relabeling(self):
        examples = [None, {}, {'level': 'unknown', 'reason': 'Observed'},
                    {'level': 'source_value', 'reason': ''},
                    {'level': 'source_value', 'reason': 'REPLACE_WITH_BASIS'},
                    {'level': 'source_value', 'reason': 'Observed', 'key_claim': 'yes'}]
        for basis in examples:
            with self.subTest(basis=basis):
                claim = self.claim()
                claim['verification_basis'] = basis
                self.assertEqual(self.run_claims(claim)['claims'][0]['status'], 'failed')

    def test_manual_and_mismatch_do_not_inflate_coverage(self):
        manual = self.claim('manual')
        manual.update(verification='manual', reason='Requires unavailable estimator review',
                      verification_basis={'level': 'tool_output', 'reason': 'Unreviewed estimator output', 'key_claim': True})
        mismatch = self.claim('wrong')
        mismatch.update(expression='x / 2', value=80,
                        verification_basis={'level': 'summary_recalculation', 'reason': 'Declared arithmetic contrast', 'key_claim': True})
        result = self.run_claims(manual, mismatch)
        self.assertEqual([r['status'] for r in result['claims']], ['not_checked', 'mismatch'])
        self.assertFalse(result['all_arithmetic_checked'])
        self.assertEqual(result['verification_coverage']['key_claims']['declared'], 2)
        self.assertEqual(result['verification_coverage']['key_claims']['passed_expression_recalculations'], 0)
        self.assertEqual(result['verification_coverage']['key_claims']['not_checked'], 1)
        self.assertEqual(result['verification_coverage']['key_claims']['failed_or_mismatch'], 1)

    def test_invalid_basis_does_not_hide_a_boolean_key_claim_declaration(self):
        for basis in [{'level': 'source_value', 'reason': '', 'key_claim': True},
                      {'level': 'unknown', 'reason': 'Unrecognized source level', 'key_claim': True},
                      {'key_claim': True}]:
            with self.subTest(basis=basis):
                claim = self.claim()
                claim['verification_basis'] = basis
                result = self.run_claims(claim)
                check = result['claims'][0]
                self.assertEqual(check['status'], 'failed')
                self.assertEqual(check['verification_scope']['declared_level'], 'unspecified')
                self.assertIsNone(check['verification_scope']['reason'])
                self.assertEqual(result['verification_coverage']['key_claims']['declared'], 1)
                self.assertEqual(result['verification_coverage']['key_claims']['failed_or_mismatch'], 1)
                self.assertEqual(result['verification_coverage']['key_claims']['review_needed'], ['C1'])


if __name__ == '__main__':
    unittest.main()
