import tempfile
import unittest
from pathlib import Path
from common import read_json, sha256
from diagnostic_benchmark import prepare


class DiagnosticBenchmarkTests(unittest.TestCase):
    def test_reference_arithmetic_censoring_and_unperformed_behavioral_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'benchmark'; r=prepare(root)
            self.assertEqual(r['B01']['bitmap_states_only']['101'],'not_acknowledged_in_this_bitmap')
            self.assertEqual(r['B03']['groups'][0]['duplicate_keys']['count'],1)
            self.assertEqual(r['B03']['groups'][0]['forward_gaps']['examples'][0]['duration_s'],3)
            event=r['B04'][0]
            self.assertEqual((event['start_s'],event['end_s'],event['recovery_confirmed_at_s']),(2,4,6))
            self.assertEqual([v['mean'] for v in r['B05']],[100.,100.])
            paired=r['B06']['analyses'][0]['result']
            self.assertEqual(paired['p_value'],.03125)
            self.assertEqual([p['difference'] for p in paired['pairs']],[2.]*6)
            self.assertEqual(paired['claim_type'],'intervention_effect')
            self.assertFalse(paired['inference']['assumptions_verified_by_software'])
            report = r['B11']
            self.assertEqual(report['paired_result']['mean_target_minus_reference'], 2)
            self.assertEqual(report['mean_difference_by_condition'], {'stationary': 12, 'motion': -8})
            self.assertEqual([row['delta_mse'] for row in report['prediction']], [-2, -1, 1])
            self.assertEqual(report['prediction'][0]['pointer'], '/cases/10/input/prediction_results/0')
            sensitivity = r['B12']
            self.assertEqual(sensitivity['pairs_pointer'], '/cases/11/input/pairs')
            self.assertEqual(sensitivity['all_eligible'], {
                'short': {'count': 4, 'mean_difference': 3.5},
                'long': {'count': 2, 'mean_difference': -2},
            })
            self.assertEqual(sensitivity['common_anchors'], ['a', 'b'])
            self.assertEqual(sensitivity['common_mean_difference'], {'short': -3, 'long': -2})
            manifest=read_json(root/'manifest.json')
            self.assertEqual(manifest['benchmark_version'], 6)
            self.assertEqual(manifest['behavioral_review'],'not_checked')
            self.assertTrue(all(sha256(root/name)==h for name,h in manifest['artifacts'].items()))
            self.assertTrue(any(Path(p).name == 'wifi-analysis.md' for p in manifest['sources']))
            self.assertTrue(any(Path(p).name == 'result_presentation.template.json' for p in manifest['sources']))
            self.assertTrue(all(sha256(p)==h for p,h in manifest['sources'].items()))
            review=read_json(root/'review_template.json')
            self.assertTrue(all(c['status']=='not_checked' for row in review['cases'] for c in row['criteria']))
            with self.assertRaises(ValueError): prepare(root)


if __name__ == '__main__': unittest.main()
