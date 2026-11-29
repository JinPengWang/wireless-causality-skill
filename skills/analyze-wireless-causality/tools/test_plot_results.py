import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from common import sha256
from causal_analysis import analyze
from compare_runs import paired_compare
from test_investigation import paired_fixture


SCRIPT = Path(__file__).with_name('plot_results.py')


class PlotResultTests(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.base = Path(self.workspace.name)

    def plot(self, kind, payload, name='plots', language='en'):
        source = self.base / f'{kind}.json'
        source.write_text(json.dumps(payload), encoding='utf-8')
        output = self.base / name
        run = self.run_plot(kind, source, output, language)
        self.assertEqual(run.returncode, 0, run.stderr)
        figures = json.loads((output / 'figures.json').read_text(encoding='utf-8'))
        self.assertTrue(figures)
        for figure in figures:
            self.assertRegex(figure['id'], r'^[A-Za-z0-9_-]+$')
            path = Path(figure['path'])
            self.assertEqual(path.parent, output.resolve())
            self.assertEqual(path.read_bytes()[:8], b'\x89PNG\r\n\x1a\n')
            self.assertEqual(figure['sha256'], sha256(path))
            self.assertEqual(figure['source']['sha256'], sha256(source))
            self.assertEqual(figure['source']['path'], str(source.resolve()))
            pointer = figure['source']['locator']['pointer']
            self.assertIsNotNone(resolve_pointer(payload, pointer))
            for panel in figure['panels']:
                for row in panel['rows']:
                    field = resolve_pointer(payload, row['locator']['pointer'])
                    if row['value'] is not None:
                        self.assertEqual(field, row['value'])
        return figures

    def run_plot(self, kind, source, output, language='en'):
        return subprocess.run([sys.executable, '-B', str(SCRIPT), '--'+kind, str(source),
                               '--output-dir', str(output), '--language', language], capture_output=True,
                              text=True, encoding='utf-8', errors='replace')

    def test_pair_and_condition_differences_keep_coverage_and_missing_runs(self):
        def summary(entity, pair, condition, mean, coverage):
            return {'run_id': f'{entity}-{pair}-{condition}', 'entity': entity, 'pair_id': pair,
                    'condition': condition, 'direction': 'downlink', 'metric': 'delivery',
                    'unit': 'Mbit/s', 'kind': 'external_interval_mean', 'definition': 'Measured delivery',
                    'mean': mean, 'valid_time_fraction': coverage}

        summaries = [summary('ref', 'p1', 'steady', 10, 1), summary('test', 'p1', 'steady', 8, .85),
                     summary('ref', 'p1', 'motion', 8, 1), summary('test', 'p1', 'motion', 13, 1),
                     summary('ref', 'p2', 'steady', 5, 1), summary('test', 'p2', 'steady', 6, 1),
                     summary('ref', 'p3', 'steady', 9, 1), summary('test', 'p4', 'steady', None, 0)]
        payload = {'summaries': summaries, 'comparisons': paired_compare(summaries, 'ref', min_pairs=2),
                   'min_coverage': .8, 'seed': 0}
        figures = self.plot('comparison', payload)
        figure = figures[0]
        panels = {panel['kind']: panel for f in figures for panel in f['panels']}
        self.assertEqual(figure['claim_type'], 'descriptive_paired')
        self.assertEqual(figure['support']['n_pairs'], 2)
        self.assertEqual(figure['support']['common_conditions'], 3)
        self.assertEqual(figure['support']['reference_cohort']['registered_runs'], 4)
        self.assertEqual(figure['support']['reference_cohort']['matched_runs'], 3)
        self.assertEqual(panels['pairs']['zero_reference'], 0)
        self.assertEqual(panels['pairs']['rows'][0]['ci95'], payload['comparisons'][0]['ci95'])
        overview = panels['pairs']['rows']
        self.assertEqual([row.get('incomplete_observation', False) for row in overview], [True, True, False])
        self.assertIn('1/3', overview[0]['note'])
        self.assertIn('1/2', overview[1]['note'])
        condition = panels['conditions']['rows']
        self.assertEqual({r['value'] for r in condition if r['value'] is not None}, {-2, 1, 5})
        self.assertTrue(any(r.get('incomplete_observation') for r in condition))
        self.assertTrue(any(r['status'] == 'unmatched_reference' and r['value'] is None for r in condition))
        self.assertTrue(any(r['status'] == 'excluded_target' and r['value'] is None for r in condition))

    def test_missing_comparisons_and_blocked_backend_are_visibly_distinct(self):
        absent = self.plot('comparison', {'summaries': [], 'comparisons': [], 'min_coverage': .8, 'seed': 0})[0]
        blocked = self.plot('comparison', {'summaries': [], 'comparisons': [
            {'status': 'blocked_no_eligible_pairs', 'reason': 'No second endpoint', 'cohorts': []}]}, 'blocked')[0]
        self.assertEqual(absent['status'], 'not_requested')
        self.assertEqual(blocked['status'], 'blocked_no_eligible_pairs')
        self.assertIsNone(blocked['panels'][0]['rows'][0]['value'])
        self.assertIsNone(blocked['panels'][0]['zero_reference'])

    def test_association_and_prediction_keep_sign_support_and_failure_states(self):
        recordings = [{'recording_id': 'r1', 'unit_id': 'A', 'status': 'executed', 'delta_mse': -.3, 'test_rows': [1, 2]},
                      {'recording_id': 'r2', 'unit_id': 'B', 'status': 'executed', 'delta_mse': .2, 'test_rows': [3]},
                      {'recording_id': 'r3', 'unit_id': 'B', 'status': 'unsupported', 'reason': 'Insufficient rows'},
                      {'recording_id': 'r4', 'unit_id': 'C', 'status': 'failed', 'reason': 'Fit failed'}]
        holds = [{'unit_id': 'A', 'status': 'executed', 'training_units': ['B'], 'recordings': [
            {'recording_id': 'r1', 'delta_mse': -.5, 'test_rows': [1, 2, 3]}], 'excluded_recordings': []},
            {'unit_id': 'B', 'status': 'partial', 'training_units': ['A'], 'recordings': [
                {'recording_id': 'r2', 'delta_mse': .4, 'test_rows': [3]}], 'excluded_recordings': [
                {'recording_id': 'r3', 'reason': 'Insufficient rows'}]},
            {'unit_id': 'C', 'status': 'failed', 'training_units': ['A', 'B'], 'recordings': [],
             'excluded_recordings': [], 'reason': 'Fit failed'}]
        analysis = task('predict', 'lagged_prediction', 'partial', {
            'claim_type': 'incremental_prediction', 'recordings': recordings, 'held_out_units': holds,
            'summary': {'n_independent_units': 2}, 'nominal_lag_s': 1, 'timing_interpretation': 'not_resolved'})
        association = task('association', 'adjusted_association', 'partial', {
            'claim_type': 'association', 'coefficient_unit': 'Mbit/s / 1', 'summary': {'n_independent_units': 1},
            'recordings': [{'recording_id': 'r1', 'unit_id': 'A', 'status': 'executed', 'coefficient': -.7,
                            'included_rows': [1, 2, 3], 'excluded_rows': [4]},
                           {'recording_id': 'r3', 'unit_id': 'B', 'status': 'unsupported',
                            'included_rows': [5], 'excluded_rows': [6], 'reason': 'Insufficient rows'}]})
        planned = {'id': 'later', 'requested_method': 'adjusted_association', 'status': 'planned',
                   'reason': 'Not executed by request', 'attempts': [], 'configuration': {'outcome': 'delivery'}}
        figures = self.plot('causal', causal_output([analysis, association, planned]))
        panels = {panel['kind']: panel for f in figures for panel in f['panels']}
        temporal = panels['temporal_holdout']
        independent = panels['independent_unit_holdout']
        self.assertEqual(temporal['unit'], '(Mbit/s)²')
        self.assertEqual([r['value'] for r in temporal['rows']], [-.3, .2, None, None])
        self.assertEqual([r['status'] for r in temporal['rows']], ['executed', 'executed', 'unsupported', 'failed'])
        self.assertEqual([r['value'] for r in independent['rows'] if r['value'] is not None], [-.5, .4])
        self.assertTrue(any(r['status'] == 'partial' and r['value'] is None for r in independent['rows']))
        self.assertTrue(any(r['status'] == 'failed' and r['value'] is None for r in independent['rows']))
        self.assertEqual(panels['association']['rows'][0]['n'], 3)
        self.assertEqual(panels['association']['rows'][0]['value'], -.7)
        self.assertTrue(any(f['status'] == 'planned' and f['claim_type'] is None for f in figures))

    def test_paired_result_uses_actual_claim_type_and_inference_status(self):
        pairs = [{'unit_id': 'A', 'status': 'executed', 'difference': 2, 'recording_ids': ['a1', 'a0']},
                 {'unit_id': 'B', 'status': 'executed', 'difference': -1, 'recording_ids': ['b1', 'b0']}]
        base = {'recordings': [], 'pairs': pairs, 'excluded_units': [{'unit_id': 'C', 'reason': 'Missing control'}],
                'summary': {'n_independent_units': 2, 'equal_unit_mean': .5}, 'design': {'type': 'randomized_paired'}}
        rejected = task('declared', 'paired_contrast', 'partial', dict(base, claim_type='association',
                        inference={'status': 'not_identified', 'reason': 'Allocation unknown'}))
        accepted = task('executed', 'paired_contrast', 'partial', dict(base, claim_type='intervention_effect',
                        inference={'status': 'executed', 'identification': 'conditional_on_declared_design'}))
        figures = self.plot('causal', causal_output([rejected, accepted]))
        by_id = {f['analysis_id']: f for f in figures}
        self.assertEqual(by_id['declared']['claim_type'], 'association')
        self.assertEqual(by_id['declared']['support']['inference_status'], 'not_identified')
        self.assertEqual(by_id['executed']['claim_type'], 'intervention_effect')
        self.assertEqual(by_id['executed']['support']['inference_status'], 'executed')
        for f in by_id.values():
            self.assertEqual(f['panels'][0]['unit'], 'Mbit/s')
            self.assertEqual([r['value'] for r in f['panels'][0]['rows']], [.5, 2, -1, None])

    def test_chinese_paired_plot_consumes_backend_json_without_reclassification(self):
        request, data = paired_fixture()
        payload = analyze(request, data)
        result = payload['analyses'][0]['result']
        figure = self.plot('causal', payload, language='zh-CN')[0]
        self.assertEqual(figure['claim_type'], result['claim_type'])
        self.assertIn('声明设计条件下', figure['panels'][0]['label'])
        self.assertEqual(figure['support']['n_independent_units'], result['summary']['n_independent_units'])
        self.assertEqual(figure['support']['outcome'], payload['analyses'][0]['configuration']['outcome'])

    def test_dense_panels_keep_every_row_and_stable_ids(self):
        recordings = [{'recording_id': f'r{i}', 'unit_id': f'p{i}', 'status': 'executed',
                       'coefficient': i-7, 'included_rows': [0, 1]} for i in range(17)]
        payload = causal_output([task('dense', 'adjusted_association', 'executed', {
            'claim_type': 'association', 'coefficient_unit': 'Mbit/s / 1', 'recordings': recordings,
            'summary': {'n_independent_units': 17}})])
        first = self.plot('causal', payload)
        second = self.plot('causal', payload, 'plots_again')
        self.assertGreater(len(first), 1)
        self.assertEqual([f['id'] for f in first], [f['id'] for f in second])
        rows = [row for f in first for p in f['panels'] for row in p['rows']]
        self.assertEqual([r['value'] for r in rows], list(range(-7, 10)))
        self.assertEqual(len({tuple(p['axis_bounds']) for f in first for p in f['panels']}), 1)

    def test_rejects_existing_output_and_incompatible_result_before_write(self):
        source = self.base / 'result.json'
        source.write_text('{"windows": []}', encoding='utf-8')
        output = self.base / 'existing'
        output.mkdir()
        witness = output / 'sentinel.txt'
        witness.write_bytes(b'retain')
        run = self.run_plot('comparison', source, output)
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(witness.read_bytes(), b'retain')
        fresh = self.base / 'fresh'
        run = self.run_plot('comparison', source, fresh)
        self.assertNotEqual(run.returncode, 0)
        self.assertFalse(fresh.exists())


class PlotLayoutTests(unittest.TestCase):
    def test_long_headers_and_recording_ids_are_inside_the_rendered_canvas(self):
        from matplotlib.figure import Figure
        from matplotlib.text import Text
        from plot_results import LABELS, draw, panel
        from plot_style import context
        from report_design import load_theme

        theme = load_theme()
        theme.update(plot_width_in=6, plot_font_pt=18)
        examples = [
            ('zh-CN', '覆盖多个测试环境与录制状态的长标题' * 5,
             '对照设备的匹配录制数／登记录制数 6/6，比较设备的匹配录制数／登记录制数 10/11',
             '远端采集点跨采集批次的中文标识' * 4),
            ('en', 'Comparison of long named recording conditions and measured delivery rates ' * 3,
             'Matched / registered reference recordings 6/6 and target recordings 10/11, including excluded subjects',
             'capture-identifier-without-spaces-' * 5),
        ]
        for language, title, notes, recording in examples:
            with self.subTest(language=language), context(theme):
                rows = [{'label': recording, 'status': 'executed', 'value': -3},
                        {'label': 'r2', 'status': 'excluded', 'value': None}]
                result = panel('example', 'Summary', rows, 'Mbit/s', 'Comparison difference')

                def inspect(figure, _filename, **_options):
                    figure.canvas.draw()
                    renderer = figure.canvas.get_renderer()
                    axes = figure.axes[0]
                    artists = figure.texts + [child for child in axes.get_children() if isinstance(child, Text)]
                    artists += axes.get_yticklabels() + [axes.xaxis.label]
                    printed = ''.join(''.join(item.get_text().split()) for item in artists)
                    self.assertIn('6/6', printed)
                    self.assertIn('10/11', printed)
                    self.assertIn(''.join(recording.split()), printed)
                    for item in artists:
                        if item.get_visible() and item.get_text().strip():
                            bbox = item.get_window_extent(renderer)
                            self.assertGreaterEqual(bbox.x0, 0, item.get_text())
                            self.assertLessEqual(bbox.x1, figure.bbox.width, item.get_text())
                            self.assertGreaterEqual(bbox.y0, 0, item.get_text())
                            self.assertLessEqual(bbox.y1, figure.bbox.height, item.get_text())
                    headline, description = [item.get_window_extent(renderer) for item in figure.texts]
                    self.assertGreater(headline.y0, description.y1)
                    self.assertGreater(description.y0, axes.bbox.y1)
                    ticks = [item.get_window_extent(renderer) for item in axes.get_yticklabels()]
                    self.assertGreater(ticks[0].y0, ticks[1].y1)

                with patch.object(Figure, 'savefig', new=inspect):
                    draw(result, title, notes, 'unused.png', theme, LABELS[language], str)


def resolve_pointer(payload, pointer):
    for token in pointer.split('/')[1:]:
        key = token.replace('~1', '/').replace('~0', '~')
        payload = payload[int(key)] if isinstance(payload, list) else payload[key]
    return payload


def task(identity, method, status, result):
    return {'id': identity, 'requested_method': method, 'method': method, 'status': status, 'result': result,
            'attempts': [{'method': method, 'status': status}],
            'configuration': {'outcome': 'delivery', 'exposure': 'signal'}}


def causal_output(tasks):
    return {'schema_version': 1, 'analyses': tasks,
            'configuration': {'variables': {'delivery': {'unit': 'Mbit/s'}, 'signal': {'unit': '1'}}}}
