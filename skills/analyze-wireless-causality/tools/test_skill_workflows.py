"""Run representative wireless investigations through their public entry points."""
import csv
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from check_reader_edition import check
from common import read_json, sha256, write_json
from profile_excursions import analyze as profile_excursions
from test_report_design import fixture
from verify_claims import resolve_pointer


TOOLS = Path(__file__).resolve().parent


def descriptor(path):
    return {'path': str(path), 'sha256': sha256(path)}


def mapped_intervals(path, run, entity, condition, pair, metric, **extra):
    return {'path': str(path), **extra,
            'metadata': {'run_id': run, 'entity': entity, 'direction': 'downlink',
                         'condition': condition, 'pair_id': pair},
            'time': {'start': 'start', 'end': 'end', 'scale': 1, 'origin': 0, 'split_policy': 'reject'},
            'metrics': [metric]}


class SkillWorkflowTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name).resolve()
        self.run_dir = self.root/'investigation'
        self.run_dir.mkdir()

    def cli(self, tool, *args):
        result = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(TOOLS/tool), *map(str, args)],
                                cwd=self.run_dir, capture_output=True, encoding='utf-8', timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_workbook_telemetry_gap_through_quality_windows_and_event(self):
        try:
            from openpyxl import Workbook
        except ImportError:
            self.skipTest('Workbook workflow requires openpyxl')
        source = self.run_dir/'telemetry.xlsx'
        book = Workbook()
        sheet = book.active
        sheet.title = 'Intervals'
        sheet.append(['start', 'end', 'delivery'])
        for start, value in [(0, 90), (1, 90), (2, 10), (4, 90), (5, 90)]:
            sheet.append([start, start+1, value])
        book.save(source)
        initial = sha256(source)
        self.cli('audit_workbooks.py', '--input', source, '--output', 'workbook.json', '--sheet', 'Intervals')
        self.assertEqual(read_json(self.run_dir/'workbook.json')['status'], 'completed')
        write_json(self.run_dir/'quality-request.json', {
            'schema_version': 1, 'source': {'path': str(source), 'sheet': 'Intervals'},
            'time': {'column': 'start', 'scale': 1, 'origin': 0}, 'density_window_s': 1, 'gap_threshold_s': 1.5,
        })
        self.cli('quality_profile.py', '--request', 'quality-request.json', '--output', 'quality.json')
        gap = read_json(self.run_dir/'quality.json')['groups'][0]['forward_gaps']
        self.assertEqual((gap['count'], gap['examples'][0]['duration_s']), (1, 2))

        metric = {'name': 'delivery', 'unit': 'Mbit/s', 'kind': 'interval_mean', 'scale': 1,
                  'column': 'delivery', 'definition': 'Receiver delivery per observed interval'}
        mapping = mapped_intervals(source, 'run-1', 'link', 'nominal', 'pair-1', metric, sheet='Intervals')
        write_json(self.run_dir/'window-request.json', {'schema_version': 1, 'window_s': 1, 'sources': [mapping]})
        self.cli('build_windows.py', '--request', 'window-request.json', '--output', 'windows.json')
        windows = read_json(self.run_dir/'windows.json')['windows']
        self.assertIsNone(next(w for w in windows if w['start_s'] == 3)['value'])
        self.cli('detect_events.py', '--windows', 'windows.json', '--run-id', 'run-1',
                 '--metric', 'delivery', '--direction', 'downlink', '--threshold', 50,
                 '--bad-direction', 'below', '--min-duration-s', 1, '--recovery-hold-s', 1,
                 '--output', 'excursions.json')
        excursion = read_json(self.run_dir/'excursions.json')['events'][0]
        self.assertEqual((excursion['start_s'], excursion['recovery_status']), (2, 'gap_censored'))
        self.cli('plot_windows.py', '--windows', 'windows.json', '--mode', 'timeline',
                 '--output-dir', 'telemetry-figures')
        figures = read_json(self.run_dir/'telemetry-figures'/'figures.json')
        self.assertEqual(figures[0]['mode'], 'timeline')
        self.assertTrue(Path(figures[0]['path']).is_file())

        write_json(self.run_dir/'event-request.json', {
            'schema_version': 1, 'data': descriptor(self.run_dir/'windows.json'),
            'pre_interval_s': [-2, 0], 'post_interval_s': [0, 4],
            'events': [{'id': 'marker', 'origin': 'external', 'evidence': 'Synthetic source marker',
                        'unit_id': 'pair-1', 'anchor_s': 2, 'anchor_uncertainty_s': 0,
                        'recordings': {'receiver': 'run-1'}}],
            'signals': [{'id': 'receiver', 'layer': 'application', 'metric': 'delivery',
                         'relative_clock_uncertainty_s': 0, 'threshold': 50,
                         'bad_direction': 'below', 'hold_s': 1}],
        })
        self.cli('event_analysis.py', '--request', 'event-request.json', '--output', 'event.json')
        response = read_json(self.run_dir/'event.json')['event_signal_results'][0]['response']
        self.assertEqual(response['followup']['status'], 'partial')
        self.assertIn([3, 4], response['gaps'])
        self.assertEqual(sha256(source), initial)

    def test_wifi_conditions_from_csv_to_grouped_report_and_moved_evidence(self):
        write_json(self.run_dir/'ba-request.json', {
            'operation': 'decode_compressed_ba', 'start_seq': 4095, 'bitmap_bits': 64,
            'wire_hex': '01 00 00 00 00 00 00 00', 'observed_sequences': [4095, 0, 99],
        })
        self.cli('wifi_frames.py', '--request', 'ba-request.json', '--output', 'ba.json')
        self.assertEqual(read_json(self.run_dir/'ba.json'), {
            '4095': 'acknowledged', '0': 'not_acknowledged_in_this_bitmap', '99': 'outside_bitmap',
        })
        source = self.run_dir/'wireless.csv'
        rows = []
        sources = []
        metric = {'name': 'delivery', 'unit': 'Mbit/s', 'kind': 'interval_mean', 'scale': 1,
                  'column': 'delivery', 'definition': 'Receiver delivery per observed interval'}
        for pair, step in [('pair-1', 0), ('pair-2', 1)]:
            for condition, difference in [('steady', 12), ('motion', -8)]:
                for entity, value in [('reference', 100+step), ('target', 100+step+difference)]:
                    run = f'{pair}-{condition}-{entity}'
                    rows.append((run, 0, 1, value))
                    sources.append(mapped_intervals(source, run, entity, condition, pair, metric,
                                                    where={'run': [run]}))
        with source.open('w', encoding='utf-8', newline='') as stream:
            table = csv.writer(stream)
            table.writerow(['run', 'start', 'end', 'delivery'])
            table.writerows(rows)
        source_hash = sha256(source)
        write_json(self.run_dir/'window-request.json', {'schema_version': 1, 'window_s': 1, 'sources': sources})
        self.cli('build_windows.py', '--request', 'window-request.json', '--output', 'windows.json')
        comparison = self.run_dir/'comparison.json'
        self.cli('compare_runs.py', '--windows', 'windows.json', '--reference', 'reference',
                 '--output', comparison)
        result = read_json(comparison)['comparisons'][0]
        self.assertEqual((result['status'], result['n_pairs'], result['mean_target_minus_reference']),
                         ('descriptive_paired', 2, 2))
        ci, motion = next((i, row) for i, row in enumerate(result['condition_contrasts'])
                          if row['condition'] == 'motion')
        self.assertEqual({row['target_minus_reference'] for row in result['condition_contrasts']}, {-8, 12})
        self.cli('plot_results.py', '--comparison', comparison, '--output-dir', 'figures')
        exhibit = next(f for f in read_json(self.run_dir/'figures'/'figures.json')
                       if f['panels'][0]['kind'] == 'conditions')

        ledger = self.run_dir/'ledger.json'
        report = fixture(self.run_dir)
        report['title'] = 'Delivery differed by condition'
        report['question'] = 'How did delivery differ across conditions?'
        evidence = {'path': comparison.name, 'sha256': sha256(comparison), 'locator': exhibit['source']['locator'],
                    'supports': 'Matched conditions and pair-level contrasts'}
        item = report['phenomena'][0]
        item.update(statement='The direction of the paired difference changes across conditions.',
                    calculation='Compare condition rows within matched pairs.',
                    evidence=[evidence], claim_ids=['C1'],
                    figures=[{'id': exhibit['id'], 'path': str(Path(exhibit['path']).relative_to(self.run_dir)),
                              'sha256': exhibit['sha256'], 'caption': 'Matched target minus reference delivery.'}])
        pointer = f'/comparisons/0/condition_contrasts/{ci}/target_minus_reference'
        claim = report['numeric_claims']['claims'][0]
        claim['statement'] = 'Motion target minus reference for the first matched pair'
        claim['value'] = -8
        claim['operands']['x']['locator']['pointer'] = pointer
        report['numeric_claims']['claims'] = [claim]
        report['numeric_claims']['artifacts']['source'] = {'path': comparison.name, 'sha256': sha256(comparison)}
        report['provenance']['artifacts'][0] = {'role': 'source', 'path': source.name, 'sha256': source_hash}
        write_json(ledger, report)
        write_json(self.run_dir/'claims.json', report['numeric_claims'])
        self.cli('verify_claims.py', '--request', 'claims.json', '--output', 'claim-checks.json')
        self.assertEqual(read_json(self.run_dir/'claim-checks.json')['claims'][0]['status'], 'passed')
        config = self.run_dir/'presentation.json'
        write_json(config, {
            'schema_version': 3, 'claim_index': 'sidecar', 'summary': 'Matched contrasts reverse across conditions.',
            'sections': [{'id': 'by-condition', 'title': 'The target gain depends on condition', 'item_ids': ['P1'],
                          'result': 'The paired difference is positive at steady and negative during motion.',
                          'evidence': [{'item_id': 'P1', 'evidence_index': 0}],
                          'claim_ids': ['C1'], 'figure_ids': [exhibit['id']]}],
            'readings': {'figure:'+exhibit['id']: 'Points lie on opposite sides of zero across conditions.'},
        })
        reader, audit = self.run_dir/'report.html', self.run_dir/'report.audit.json'
        self.cli('write_report.py', '--ledger', ledger, '--presentation', config,
                 '--format', 'html', '--output', reader)
        request = {'schema_version': 1, 'renderer': {'kind': 'standard'},
                   'ledger': descriptor(ledger), 'presentation': descriptor(config),
                   'reader': descriptor(reader), 'audit': descriptor(audit)}
        self.assertEqual(check(request, self.run_dir)['status'], 'passed')
        frozen = self.root/'frozen'
        self.cli('snapshot_report.py', '--ledger', ledger, '--presentation', config,
                 '--export-audit', audit, '--output-dir', '../frozen')
        self.assertEqual(sha256(source), source_hash)

        received = self.root/'received'
        received.mkdir()
        shutil.copyfile(audit, received/audit.name)
        self.assertEqual(frozen.resolve().parent, self.root.resolve())
        self.assertEqual(self.run_dir.resolve().parent, self.root.resolve())
        self.assertEqual(received.resolve().parent, self.root.resolve())
        frozen.rename(received/'frozen')
        self.run_dir.rename(self.root/'unavailable-original')
        self.run_dir = received
        delivered_audit = read_json(received/audit.name)
        group = delivered_audit['reader_index']['sections']['by-condition']
        claimed = resolve_pointer(delivered_audit, group['claims']['C1']['claim'])
        archived = read_json(received/'frozen'/'ledger.json')
        copied = archived['numeric_claims']['artifacts']['source']
        source_copy = received/'frozen'/copied['path']
        self.assertEqual(sha256(source_copy), copied['sha256'])
        self.assertEqual(resolve_pointer(read_json(source_copy), claimed['operands']['x']['locator']['pointer']),
                         motion['target_minus_reference'])
        self.cli(received/'frozen'/'reexport.py', '--output-dir', 'exported', '--format', 'html')
        self.assertFalse((received/'frozen'/'exported').exists())
        moved_audit = received/'exported'/'report.audit.json'
        exported = read_json(moved_audit)
        self.assertEqual(exported['reader_index'], delivered_audit['reader_index'])
        self.assertEqual(Path(exported['ledger_base']), received/'frozen')
        request.update(ledger=descriptor(received/'frozen'/'ledger.json'),
                       presentation=descriptor(received/'frozen'/'configuration'/'presentation.json'),
                       reader=descriptor(received/'exported'/'report.html'), audit=descriptor(moved_audit))
        self.assertEqual(check(request, received)['status'], 'passed')

    def test_performance_excursion_profile_selection_and_reader(self):
        source = self.run_dir/'synthetic-delivery.csv'
        tracks = {
            'mild': [100, 100, 100, 60, 60, 95, 100],
            'typical': [100, 100, 100, 60, 50, 95, 100],
            'severe': [100, 100, 100, 40, 40, 95, 100],
            'comparator': [100, 100, 100, 70, 70, 95, 100],
            'gap': [100, 100, 60, 50, None, 95, 100],
            'partial-context': [100, 100, 100, None, 95, 95, 100],
            'short': [100, 100, 60, 90, 95, 95, 100],
        }
        with source.open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(['run', 'start', 'end', 'delivery'])
            writer.writerows((name, i, i + 1, value) for name, values in tracks.items()
                             for i, value in enumerate(values) if value is not None)
        original_hash = sha256(source)
        metric = {'name': 'delivery', 'unit': 'Mbit/s', 'kind': 'interval_mean', 'scale': 1,
                  'column': 'delivery', 'definition': 'Synthetic receiver delivery per observed interval'}
        sources = [mapped_intervals(source, name, name, 'matched-test',
                                    'matched-pair' if name in {'typical', 'comparator', 'partial-context'} else name,
                                    metric, where={'run': [name]})
                   for name in tracks]
        write_json(self.run_dir/'windows-request.json', {'schema_version': 1, 'window_s': 1, 'sources': sources})
        self.cli('build_windows.py', '--request', 'windows-request.json', '--output', 'windows.json')
        windows = self.run_dir/'windows.json'
        request = {'schema_version': 1, 'data': {'path': windows.name, 'sha256': sha256(windows)},
                   'metric': 'delivery', 'direction': 'downlink', 'threshold': 70, 'bad_direction': 'below',
                   'threshold_basis': 'Synthetic acceptance requirement', 'min_duration_s': 2, 'recovery_hold_s': 2,
                   'run_ids': list(tracks)}
        profile_request = self.run_dir/'profile-request.json'
        profile = self.run_dir/'profile.json'
        write_json(profile_request, request)
        self.cli('profile_excursions.py', '--request', profile_request, '--output', profile)
        result = read_json(profile)
        self.assertTrue(result['inputs_unchanged'])
        units = {record['run_id']: record for record in result['recordings']}
        choice = result['selection']
        self.assertEqual((choice['candidate_events'], choice['typical']['run_id'],
                          choice['typical']['scope'], choice['threshold_comparator']['run_id']),
                         (3, 'typical', 'complete_event', 'comparator'))
        pointer = choice['typical']['event_pointer']
        event = resolve_pointer(result, pointer)
        self.assertEqual((event['start_s'], event['end_s'], event['integrated_excursion'],
                          event['recovery_start_s'], event['recovery_confirmed_at_s']),
                         (3, 5, 30, 5, 7))
        self.assertTrue(event['end_observed'])
        self.assertEqual((units['typical']['p10'], units['typical']['threshold_crossing_seconds']), (50, 2))
        self.assertEqual((units['gap']['valid_seconds'], units['gap']['unassessable_seconds']), (6, 1))
        self.assertEqual(units['partial-context']['status'], 'no_crossing_in_partial_support')
        self.assertEqual((units['short']['threshold_crossing_seconds'], units['short']['qualified_excursion_seconds']), (1, 0))
        gap = units['gap']['events'][0]
        self.assertEqual((gap['recovery_status'], gap['recovery_followup_end_s'], gap['recovery_start_s']),
                         ('gap_censored', 4, None))
        self.assertFalse(gap['end_observed'])

        # Event timing is confirmed by a separately registered external marker.
        write_json(self.run_dir/'anchor-request.json', {
            'schema_version': 1, 'data': request['data'], 'pre_interval_s': [-2, 0], 'post_interval_s': [0, 5],
            'events': [{'id': 'marker', 'unit_id': 'matched-pair', 'anchor_s': 2, 'anchor_uncertainty_s': 0,
                        'origin': 'external', 'evidence': 'Synthetic input-side marker',
                        'recordings': {'receiver': 'typical'}}],
            'signals': [{'id': 'receiver', 'metric': 'delivery', 'layer': 'application',
                         'relative_clock_uncertainty_s': 0, 'threshold': 70, 'bad_direction': 'below', 'hold_s': 2}],
        })
        self.cli('event_analysis.py', '--request', 'anchor-request.json', '--output', 'anchor-result.json')
        aligned = read_json(self.run_dir/'anchor-result.json')['event_signal_results'][0]['response']
        self.assertEqual(aligned['lag_bounds_s'], [1, 2])
        self.assertTrue(aligned['strictly_after_anchor'])
        self.assertEqual(result['time_basis'], 'source_relative')

        self.cli('plot_windows.py', '--windows', windows, '--metric', 'delivery', '--direction', 'downlink',
                 '--mode', 'timeline', '--run-id', 'typical', '--run-id', 'gap', '--min-coverage', 1,
                 '--threshold', 70, '--output-dir', 'traces')
        visual, = read_json(self.run_dir/'traces'/'figures.json')
        self.assertEqual((set(visual['run_ids']), visual['threshold'], visual['min_coverage']),
                         ({'typical', 'gap'}, 70, 1))
        self.assertEqual(visual['source'], descriptor(windows))
        self.assertEqual(visual['sha256'], sha256(visual['path']))
        self.assertEqual(visual['svg']['sha256'], sha256(visual['svg']['path']))

        # Bind the actual excursion result and chart to the existing reader contract.
        ledger = fixture(self.run_dir)
        duration = pointer + '/duration_s'
        boundary = 'An observation gap interrupted recovery follow-up in the other recording.'
        ledger.update(title='Delivery recovered after the observed dip',
                      scope='Synthetic recordings of one downlink outcome.')
        item = ledger['phenomena'][0]
        item.update(statement='The selected delivery dip lasted 2 seconds.', claim_ids=['C1'],
                    calculation='Duration of the contiguous excursion and its recovery follow-up.',
                    limitations=boundary, evidence=[{**descriptor(profile), 'supports': 'Excursions and recovery',
                                                     'locator': {'type': 'json_pointer', 'pointer': '/recordings'}}],
                    figures=[{'id': visual['id'], 'path': visual['path'], 'sha256': visual['sha256'],
                              'caption': 'Receiver delivery and dashed threshold on the source-relative time axes.'}])
        claim = ledger['numeric_claims']['claims'][0]
        claim.update(statement='Duration of the selected excursion', value=2, unit='s')
        claim['operands']['x'].update(unit='s', unit_basis='Fully observed normalized interval time',
                                      locator={'type': 'json_pointer', 'pointer': duration})
        ledger['numeric_claims'].update(artifacts={'source': descriptor(profile)}, claims=[claim])
        write_json(self.run_dir/'ledger.json', ledger)
        reading = 'The selected trace returns above threshold at 5 seconds. The blank interval interrupts follow-up in the other trace.'
        presentation = {'schema_version': 3, 'claim_index': 'sidecar', 'summary': item['statement'],
                        'sections': [{'id': 'delivery', 'title': 'Observed dip and recovery', 'item_ids': ['P1'],
                                      'result': item['statement'], 'limitations': boundary,
                                      'claim_ids': ['C1'], 'figure_ids': [visual['id']],
                                      'evidence': [{'item_id': 'P1', 'evidence_index': 0}]}],
                        'readings': {'figure:'+visual['id']: reading}}
        write_json(self.run_dir/'presentation.json', presentation)
        self.cli('write_report.py', '--ledger', 'ledger.json', '--presentation', 'presentation.json',
                 '--format', 'html', '--output', 'report.html')
        reader = self.run_dir/'report.html'
        audit = self.run_dir/'report.audit.json'
        self.assertIn(reading, reader.read_text(encoding='utf-8'))
        verified = {'schema_version': 1, 'renderer': {'kind': 'standard'}, 'reader': descriptor(reader),
                    'audit': descriptor(audit), 'ledger': descriptor(self.run_dir/'ledger.json'),
                    'presentation': descriptor(self.run_dir/'presentation.json')}
        self.assertEqual(check(verified, self.run_dir)['status'], 'passed')
        report_audit = read_json(audit)
        group = report_audit['reader_index']['sections']['delivery']
        checked = resolve_pointer(report_audit, group['claims']['C1']['claim'])
        self.assertEqual(checked['operands']['x']['locator']['pointer'], duration)
        self.assertEqual(sha256(source), original_hash)

    def test_excursion_profile_separates_partial_or_unobserved_time_from_valid_zero(self):
        request = {'schema_version': 1, 'metric': 'jitter', 'direction': 'unknown',
                   'bad_direction': 'above', 'threshold': 12, 'threshold_basis': 'Synthetic upper limit',
                   'min_duration_s': .5, 'recovery_hold_s': .5}
        measured = {'metric': 'jitter', 'direction': 'unknown', 'condition': 'unknown', 'pair_id': 'unpaired',
                    'entity': 'endpoint', 'unit': 'ms', 'definition': 'Synthetic interval mean jitter'}
        rows = [
            {**measured, 'run_id': run, 'start_s': i / 2, 'end_s': (i + 1) / 2,
             'value': value, 'coverage': coverage}
            for run, series in {
                'gap': [(17, 1), (5, .8), (0, 1)],
                'unobserved': [(None, 0)], 'valid-zero': [(0, 1)],
            }.items()
            for i, (value, coverage) in enumerate(series)
        ]
        result = profile_excursions(request, {'windows': rows})
        by_id = {row['run_id']: row for row in result['recordings']}
        event = by_id['gap']['events'][0]
        self.assertEqual((event['integrated_excursion'], event['onset_observed'], event['recovery_status']),
                         (2.5, False, 'gap_censored'))
        self.assertEqual((by_id['gap']['valid_seconds'], by_id['gap']['threshold_crossing_seconds']), (1, .5))
        self.assertEqual(result['selection']['typical']['scope'], 'observed_excerpt')
        self.assertIsNone(result['selection']['threshold_comparator'])
        self.assertEqual(by_id['unobserved']['status'], 'unobserved')
        self.assertIsNone(by_id['unobserved']['threshold_crossing_seconds'])
        self.assertEqual((by_id['valid-zero']['p90'], by_id['valid-zero']['threshold_crossing_seconds']), (0, 0))
        # A return bin can be observed even when the requested recovery hold is censored.
        short = [r for r in rows if r['run_id'] == 'gap'][1:]
        short[0] = {**short[0], 'value': 17, 'coverage': 1}
        tail = profile_excursions({**request, 'recovery_hold_s': 1}, {'windows': short})['recordings'][0]['events'][0]
        self.assertEqual((tail['end_observed'], tail['recovery_status']), (True, 'right_censored'))
        with self.assertRaisesRegex(ValueError, 'No selected metric/direction windows'):
            profile_excursions({**request, 'run_ids': ['absent']}, {'windows': rows})
