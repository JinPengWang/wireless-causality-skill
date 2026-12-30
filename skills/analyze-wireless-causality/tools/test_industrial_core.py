"""Industrial core regressions: cross-platform paths, encodings, formats, scale and coverage policies."""
import ctypes
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from build_windows import build
from check_environment import inspect_environment
from check_report_layout import check as check_layout
from common import (canonical_path, compress_row_ranges, expand_row_ranges,
                    resolve_configured_path, sha256, table_rows, write_json)
from compare_runs import _exact_prefix_sums, summarize, weighted_quantile
from detect_events import detect
from evidence_model import verify_figure
from quality_profile import profile
from test_report_design import fixture, presentation
from write_report import render


TOOLS = Path(__file__).resolve().parent


def _windows_short_path(path):
    if os.name != 'nt':
        return str(path)
    buf = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, len(buf))
    return buf.value if 0 < length < len(buf) else str(path)


class IndustrialCoreTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()

    def test_canonical_path_handles_windows_short_paths_and_companions(self):
        spaced = self.root / 'Engineer Workspace 01'
        spaced.mkdir()
        report = fixture(spaced)
        html_path = spaced / 'diagnosis.html'
        render(report, spaced, html_path, presentation=presentation(), output_format='html')
        audit = spaced / 'diagnosis.audit.json'
        short_audit = _windows_short_path(audit)
        self.assertEqual(canonical_path(short_audit, follow_symlinks=False), audit)
        result = check_layout(html_path, spaced / 'layout.json', use_browser=False, companions=[short_audit])
        self.assertEqual(result['static']['status'], 'passed')
        self.assertEqual(len(result['companions']), 1)
        self.assertEqual(result['companions'][0]['path'], str(audit))
        self.assertEqual(result['companions'][0]['status'], 'unchanged')

    def test_row_range_compression_round_trip(self):
        rows = [1, 2, 3, 4, 7, 10, 11, 12, 12, 20]
        compressed = compress_row_ranges(rows)
        self.assertEqual(compressed, [[1, 4], 7, [10, 12], 20])
        self.assertEqual(expand_row_ranges(compressed), [1, 2, 3, 4, 7, 10, 11, 12, 20])
        self.assertEqual(expand_row_ranges([5, 6, 8]), [5, 6, 8])

    def test_gb18030_csv_and_jsonl_readers_with_path_base_request_dir(self):
        sub = self.root / 'run_a'
        data_dir = sub / 'raw'
        cfg_dir = sub / 'logs'
        data_dir.mkdir(parents=True)
        cfg_dir.mkdir(parents=True)

        csv_path = data_dir / 'sle_gbk.csv'
        csv_text = '开始时间,结束时间,设备名称,吞吐量\n0,1,星闪耳机A,120\n1,2,星闪耳机A,40\n2,3,星闪耳机A,130\n'
        csv_path.write_bytes(csv_text.encode('gb18030'))

        # Wrong default UTF-8 decoding gives an actionable encoding error.
        with self.assertRaisesRegex(ValueError, 'source.encoding'):
            list(table_rows(csv_path))

        req = {
            'schema_version': 1,
            'path_base': 'request_dir',
            'compact_source_rows': True,
            'window_s': 1.0,
            'sources': [{
                'path': '../raw/sle_gbk.csv',
                'encoding': 'gb18030',
                'where': {'设备名称': ['星闪耳机A']},
                'metadata': {'run_id': 'r1', 'entity': 'earbud', 'direction': 'dl', 'condition': 'norm', 'pair_id': 'p1'},
                'time': {'start': '开始时间', 'end': '结束时间', 'scale': 1.0, 'origin': 0.0, 'split_policy': 'reject'},
                'metrics': [{'name': 'tp', 'unit': 'kbps', 'kind': 'interval_mean', 'column': '吞吐量',
                             'scale': 1.0, 'definition': 'Downlink throughput'}]
            }]
        }
        req_path = cfg_dir / 'window_req.json'
        out_path = cfg_dir / 'windows.json'
        write_json(req_path, req)
        proc = subprocess.run([sys.executable, '-B', str(TOOLS / 'build_windows.py'),
                               '--request', str(req_path), '--output', str(out_path), '--compact-json'],
                              cwd=self.root, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(out_path.read_text(encoding='utf-8'))
        self.assertEqual(payload['source_rows_encoding'], 'closed_ranges')
        self.assertEqual([w['value'] for w in payload['windows']], [120.0, 40.0, 130.0])

        # JSONL stream support + schema drift rejection.
        jsonl_path = data_dir / 'stream.jsonl'
        jsonl_path.write_text('{"t": 0, "v": 10}\n{"t": 1, "v": 20}\n', encoding='utf-8')
        rows = list(table_rows(jsonl_path))
        self.assertEqual(rows, [(1, {'t': 0, 'v': 10}), (2, {'t': 1, 'v': 20})])
        bad_jsonl = data_dir / 'bad.jsonl'
        bad_jsonl.write_text('{"t": 0, "v": 10}\n{"t": 1, "x": 20}\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'schema mismatch'):
            list(table_rows(bad_jsonl))

        # Quality profile with path_base='request_dir' and gb18030 encoding.
        q_req = {
            'schema_version': 1,
            'path_base': 'request_dir',
            'source': {'path': '../raw/sle_gbk.csv', 'encoding': 'gb18030'},
            'time': {'column': '开始时间', 'scale': 1.0, 'origin': 0.0},
            'identity_columns': ['设备名称'],
            'density_window_s': 1.0,
            'gap_threshold_s': 2.0,
        }
        q_res = profile(q_req, base=cfg_dir)
        self.assertEqual(q_res['valid_time_rows'], 3)
        self.assertEqual(q_res['groups'][0]['identity'], {'设备名称': '星闪耳机A'})

    def test_detect_events_partial_coverage_opt_in_and_strict_default(self):
        base_meta = {'run_id': 'r1', 'entity': 'e1', 'direction': 'dl', 'condition': 'c1', 'pair_id': 'p1',
                     'metric': 'tp', 'unit': 'Mbps', 'definition': 'rate', 'kind': 'interval_mean'}
        rows = [
            {**base_meta, 'start_s': 0.0, 'end_s': 1.0, 'value': 100.0, 'coverage': 1.0, 'source_rows': [[1, 3]]},
            {**base_meta, 'start_s': 1.0, 'end_s': 2.0, 'value': 10.0, 'coverage': 0.85, 'source_rows': [[4, 6]]},
            {**base_meta, 'start_s': 2.0, 'end_s': 3.0, 'value': 100.0, 'coverage': 0.9, 'source_rows': [[7, 9]]},
        ]
        # Default strict mode rejects 0.85 coverage window even when min_coverage=0.8.
        strict = detect(rows, 50.0, 'below', 1.0, 0.8, 1.0)
        self.assertEqual(strict, [])

        # Opt-in allow_partial_coverage evaluates windows >= min_coverage and expands compressed source_rows.
        partial = detect(rows, 50.0, 'below', 1.0, 0.8, 1.0, allow_partial_coverage=True)
        self.assertEqual(len(partial), 1)
        self.assertEqual(partial[0]['recovery_status'], 'observed')
        self.assertEqual(partial[0]['continuity_mode'], 'partial_coverage_threshold')
        self.assertEqual(partial[0]['partial_windows_included'], 1)
        self.assertEqual(partial[0]['source_rows'], [4, 5, 6])

    def test_exact_prefix_sums_and_weighted_quantile_match_fsum(self):
        rng = np.random.default_rng(42)
        values = rng.normal(50.0, 15.0, size=500).tolist()
        weights = (rng.uniform(0.01, 2.0, size=500) * 1e-3 + rng.choice([1e-12, 1.0], size=500)).tolist()
        prefix = _exact_prefix_sums(weights)
        for i in [0, 1, 17, 123, 250, 499]:
            self.assertEqual(prefix[i], math.fsum(weights[:i + 1]))
        # Compare against direct reference computation.
        order = np.argsort(values)
        v = np.asarray(values)[order]
        w = np.asarray(weights)[order].tolist()
        total = math.fsum(w)
        for q in (0.1, 0.5, 0.9):
            target = q * total - 4 * math.ulp(total)
            expected = next(float(v[i]) for i in range(len(w)) if math.fsum(w[:i + 1]) >= target)
            self.assertEqual(weighted_quantile(values, weights, q), expected)

    def test_environment_reports_pillow_and_parquet_and_verify_figure_error(self):
        env = inspect_environment(None)
        self.assertIn('images', env['capabilities'])
        self.assertIn('parquet', env['capabilities'])
        self.assertIn('Pillow', env['packages'])
        png = self.root / 'sample.png'
        png.write_bytes(b'\x89PNG\r\n\x1a\n')
        with patch.dict(sys.modules, {'PIL': None, 'PIL.Image': None}):
            with self.assertRaisesRegex(ImportError, 'Pillow'):
                verify_figure(png)

    def test_resolve_configured_path_validation(self):
        with self.assertRaises(ValueError):
            resolve_configured_path('a.csv', request_dir=self.root, path_base='invalid')

    def test_audit_regressions_jsonl_whitespace_redaction_fallback_and_precision(self):
        # 1. JSONL keys with leading/trailing whitespace map cleanly to stripped headers.
        ws_jsonl = self.root / 'spaced_keys.jsonl'
        ws_jsonl.write_text('{" time ": 1, " val ": 2}\n{" time ": 3, " val ": 4}\n', encoding='utf-8')
        self.assertEqual(list(table_rows(ws_jsonl)), [(1, {'time': 1, 'val': 2}), (2, {'time': 3, 'val': 4})])

        # 2. Snapshot redactor preserves URLs and JSON pointers while redacting real host paths.
        from snapshot_report import _PathRedactor
        redactor = _PathRedactor()
        sample = (r'See https://example.com/a/b/c and http://host/p/q pointer /phenomena/0/evidence/0 '
                  r'and host C:\Users\Alice\proj\data.csv and /home/alice/run/log.json')
        redacted = redactor.redact_text(sample)
        self.assertIn('https://example.com/a/b/c', redacted)
        self.assertIn('http://host/p/q', redacted)
        self.assertIn('/phenomena/0/evidence/0', redacted)
        self.assertNotIn('Alice', redacted)
        self.assertNotIn('alice', redacted)

        # 3. Causal fallback from adjusted_association to binary_outcome_association with discrete string controls.
        from causal_analysis import analyze as run_causal
        data = {'schema_version': 1, 'sources': [], 'records': [
            {'recording_id': 'r1', 'unit_id': 'u1', 'time_s': float(i),
             'values': {'stall': 1 if (i % 2 == 1 and i >= 4) else 0,
                        'low_snr': 1 if i >= 4 else 0,
                        'band': '5G' if i % 2 == 0 else '2.4G'}}
            for i in range(12)
        ]}
        req = {
            'schema_version': 1, 'question': 'Does low SNR associate with stalls?',
            'scope': 'Synthetic fallback check', 'independent_unit_definition': 'One unit',
            'observation_weighting': 'equal_rows_within_recording', 'relative_clock_uncertainty_s': None,
            'variables': {
                'stall': {'meaning': 'Stall indicator', 'unit': '1', 'time_scale': '1s', 'role': 'outcome', 'derived_from': []},
                'low_snr': {'meaning': 'Low SNR flag', 'unit': '1', 'time_scale': '1s', 'role': 'exposure', 'derived_from': []},
                'band': {'meaning': 'RF band label', 'unit': 'category', 'time_scale': '1s', 'role': 'control', 'derived_from': []},
            },
            'analyses': [{
                'id': 'A1', 'method': 'adjusted_association', 'fallback': 'binary_outcome_association',
                'mode': 'execute', 'outcome': 'stall', 'exposure': 'low_snr',
                'controls': ['band'], 'control_rationale': {'band': 'Band confounds link margin'},
                'assumptions': ['Synthetic stratified check'],
            }],
            'multiplicity': {'method': 'none', 'rationale': 'Descriptive association only', 'families': {}},
        }
        causal_res = run_causal(req, data)
        self.assertFalse(causal_res['has_execution_failures'])
        self.assertEqual(causal_res['analyses'][0]['status'], 'executed')
        self.assertEqual(causal_res['analyses'][0]['method'], 'binary_outcome_association')
        self.assertEqual([a['method'] for a in causal_res['analyses'][0]['attempts']],
                         ['adjusted_association', 'binary_outcome_association'])

        # 4. detect_events CLI accurately counts excluded partial windows under --allow-partial-coverage.
        w_file = self.root / 'partial_windows.json'
        base_meta = {'run_id': 'r1', 'entity': 'e1', 'direction': 'dl', 'condition': 'c1', 'pair_id': 'p1',
                     'metric': 'tp', 'unit': 'Mbps', 'definition': 'rate', 'kind': 'interval_mean'}
        write_json(w_file, {'windows': [
            {**base_meta, 'start_s': 0.0, 'end_s': 1.0, 'value': 100.0, 'coverage': 1.0},
            {**base_meta, 'start_s': 1.0, 'end_s': 2.0, 'value': 10.0, 'coverage': 0.85},
            {**base_meta, 'start_s': 2.0, 'end_s': 3.0, 'value': 10.0, 'coverage': 0.50},
            {**base_meta, 'start_s': 3.0, 'end_s': 4.0, 'value': 100.0, 'coverage': 1.0},
        ]})
        ev_out = self.root / 'events_partial.json'
        proc = subprocess.run([
            sys.executable, '-B', str(TOOLS / 'detect_events.py'),
            '--windows', str(w_file), '--run-id', 'r1', '--metric', 'tp', '--direction', 'dl',
            '--threshold', '50', '--bad-direction', 'below', '--min-duration-s', '1',
            '--recovery-hold-s', '1', '--min-coverage', '0.8', '--allow-partial-coverage',
            '--output', str(ev_out),
        ], cwd=self.root, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        ev_data = json.loads(ev_out.read_text(encoding='utf-8'))
        self.assertEqual(ev_data['partial_windows_excluded_from_continuity'], 1)

        # 5. diff_counters accepts 64-bit max_wrap_delta > 2**53 without float64 rounding overflow.
        from diff_counters import _validate_request as validate_diff
        cfg = validate_diff({
            'schema_version': 1, 'source': {'path': 'a.csv'}, 'series_columns': ['s'],
            'time': {'column': 't', 'scale': 1.0, 'max_gap_s': 10.0},
            'counters': [{'column': 'c', 'output_column': 'dc', 'bit_width': 64,
                          'rollover_policy': 'wrap_unsigned', 'max_wrap_delta': (1 << 64) - 10}],
        })
        self.assertEqual(str(cfg['counters'][0]['max_wrap_delta']), str((1 << 64) - 10))

        # 6. align_clocks turns Decimal Inexact overflow into ValueError cleanly.
        from align_clocks import align_clocks
        ext_csv = self.root / 'extreme.csv'
        ext_csv.write_text('t\n1e-80\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Decimal precision'):
            align_clocks({
                'schema_version': 1, 'source': {'path': str(ext_csv)},
                'time_column': 't', 'source_time_scale': 1.0,
                'transform': {'source_clock_id': 'a', 'target_clock_id': 'b',
                              'offset_s': 1e30, 'base_uncertainty_s': 0.0,
                              'anchor_evidence': 'Synthetic extreme spread test'},
            }, self.root / 'extreme_out.csv', base=self.root)


if __name__ == '__main__':
    unittest.main()
