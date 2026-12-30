"""Unit tests for cumulative counter differencing (tools/diff_counters.py)."""
import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import diff_counters as dc_mod
from build_windows import build as build_windows
from common import read_json, sha256, write_json
from diff_counters import diff_counters, main


TOOLS = Path(__file__).resolve().parent
ASSETS = TOOLS.parent / 'assets'


def _read_csv_dicts(path):
    with Path(path).open('r', encoding='utf-8', newline='') as stream:
        reader = csv.DictReader(stream)
        return reader.fieldnames, list(reader)


class DiffCountersTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_normal_multi_series_carry_columns_and_build_windows_integration(self):
        src = self.root / 'counters.csv'
        src.write_text(
            'device,link_hdl,ts_ms,tx_bytes,rx_pkts,condition,mcs\n'
            'devA,1,10000,1000,10,clean,7\n'
            'devB,2,10000,5000,50,noisy,3\n'
            'devA,1,11000,2500,25,clean,8\n'
            'devB,2,11000,5400,54,noisy,2\n'
            'devA,1,12000,4000,40,interfered,5\n',
            encoding='utf-8',
        )
        req = {
            'schema_version': 1,
            'source': {'path': src.name},
            'series_columns': ['device', 'link_hdl'],
            'time': {'column': 'ts_ms', 'scale': 0.001, 'origin': 10.0, 'max_gap_s': 2.0},
            'counters': [
                {'column': 'tx_bytes', 'output_column': 'tx_bytes_delta'},
                {'column': 'rx_pkts', 'output_column': 'rx_pkts_delta'},
            ],
            'carry_columns': ['condition', 'mcs'],
        }
        table_out = self.root / 'deltas.csv'
        audit = diff_counters(req, table_out, base=self.root)

        self.assertEqual(audit['n_series'], 2)
        self.assertEqual(audit['emitted_intervals'], 3)
        self.assertEqual(audit['source']['scanned_rows'], 5)
        self.assertEqual(audit['source']['selected_rows'], 5)
        self.assertEqual(audit['table_output']['sha256'], sha256(table_out))
        self.assertEqual(audit['source']['sha256'], sha256(src))
        for bucket in audit['diagnostics'].values():
            self.assertEqual(bucket['count'], 0)

        headers, rows = _read_csv_dicts(table_out)
        self.assertEqual(
            headers,
            [
                'device', 'link_hdl',
                'interval_start_s', 'interval_end_s', 'dt_s', 'start_source_row', 'end_source_row',
                'tx_bytes_delta', 'rx_pkts_delta',
                'condition', 'mcs',
            ],
        )
        self.assertEqual(rows, [
            {
                'device': 'devA', 'link_hdl': '1',
                'interval_start_s': '0', 'interval_end_s': '1', 'dt_s': '1',
                'start_source_row': '2', 'end_source_row': '4',
                'tx_bytes_delta': '1500', 'rx_pkts_delta': '15',
                'condition': 'clean', 'mcs': '8',
            },
            {
                'device': 'devB', 'link_hdl': '2',
                'interval_start_s': '0', 'interval_end_s': '1', 'dt_s': '1',
                'start_source_row': '3', 'end_source_row': '5',
                'tx_bytes_delta': '400', 'rx_pkts_delta': '4',
                'condition': 'noisy', 'mcs': '2',
            },
            {
                'device': 'devA', 'link_hdl': '1',
                'interval_start_s': '1', 'interval_end_s': '2', 'dt_s': '1',
                'start_source_row': '4', 'end_source_row': '6',
                'tx_bytes_delta': '1500', 'rx_pkts_delta': '15',
                'condition': 'interfered', 'mcs': '5',
            },
        ])

        # Verify direct downstream consumption by build_windows.py.
        w_req = {
            'schema_version': 1,
            'path_base': 'request_dir',
            'window_s': 1.0,
            'sources': [{
                'path': table_out.name,
                'where': {'device': ['devA'], 'link_hdl': ['1']},
                'metadata': {
                    'run_id': 'run1', 'entity': 'devA', 'direction': 'ul',
                    'condition': 'mixed', 'pair_id': 'p1',
                },
                'time': {
                    'start': 'interval_start_s', 'end': 'interval_end_s',
                    'scale': 1.0, 'origin': 0.0, 'split_policy': 'reject',
                },
                'metrics': [{
                    'name': 'tx_kbps', 'unit': 'kbps', 'kind': 'interval_amount',
                    'column': 'tx_bytes_delta', 'scale': 8e-3,
                    'definition': 'Transmitted kilobits per second from audited counter deltas',
                }],
            }],
        }
        windows = build_windows(w_req, base=self.root)['windows']
        self.assertEqual([w['value'] for w in windows], [12.0, 12.0])

    def test_16_32_and_64_bit_unsigned_rollover_vs_mark_missing_reset(self):
        src = self.root / 'wrap.csv'
        u16_hi = 65530
        u32_hi = (1 << 32) - 6
        u64_hi = (1 << 64) - 6
        src.write_text(
            'dev,t,c16,c32,c64\n'
            f'a,0,{u16_hi},{u32_hi},{u64_hi}\n'
            'a,1,5,14,4\n'
            'a,2,20,30,14\n',
            encoding='utf-8',
        )
        req = {
            'schema_version': 1,
            'source': {'path': src.name},
            'series_columns': ['dev'],
            'time': {'column': 't', 'scale': 1.0, 'max_gap_s': 5.0},
            'counters': [
                {'column': 'c16', 'output_column': 'c16_wrap', 'bit_width': 16, 'rollover_policy': 'wrap_unsigned'},
                {'column': 'c16', 'output_column': 'c16_strict', 'rollover_policy': 'mark_missing'},
                {'column': 'c32', 'output_column': 'c32_wrap', 'bit_width': 32, 'rollover_policy': 'wrap_unsigned'},
                {'column': 'c64', 'output_column': 'c64_wrap', 'bit_width': 64, 'rollover_policy': 'wrap_unsigned'},
            ],
        }
        table_out = self.root / 'wrapped.csv'
        audit = diff_counters(req, table_out, base=self.root)
        _, rows = _read_csv_dicts(table_out)

        self.assertEqual(rows[0]['c16_wrap'], '11')
        self.assertEqual(rows[0]['c16_strict'], '')
        self.assertEqual(rows[0]['c32_wrap'], '20')
        self.assertEqual(rows[0]['c64_wrap'], '10')
        self.assertEqual(rows[1]['c16_wrap'], '15')
        self.assertEqual(rows[1]['c16_strict'], '15')
        self.assertEqual(rows[1]['c32_wrap'], '16')
        self.assertEqual(rows[1]['c64_wrap'], '10')

        self.assertEqual(audit['diagnostics']['counter_rollovers']['count'], 3)
        self.assertEqual(audit['diagnostics']['counter_resets']['count'], 1)
        self.assertEqual(audit['per_counter']['c16_strict']['counter_resets']['examples'][0]['source_rows'], [2, 3])
        self.assertEqual(audit['per_counter']['c16_strict']['missing_deltas'], 1)
        self.assertEqual(audit['per_counter']['c16_strict']['valid_deltas'], 1)
        self.assertEqual(audit['per_counter']['c64_wrap']['counter_rollovers']['examples'][0]['wrapped_delta'], 10)

    def test_max_wrap_delta_distinguishes_plausible_rollover_from_reset(self):
        src = self.root / 'bounded_wrap.csv'
        src.write_text(
            'dev,t,cnt\n'
            'a,0,65500\n'
            'a,1,10\n'
            'a,2,20000\n'
            'a,3,10\n',
            encoding='utf-8',
        )
        req = {
            'schema_version': 1,
            'source': {'path': src.name},
            'series_columns': ['dev'],
            'time': {'column': 't', 'scale': 1.0, 'max_gap_s': 2.0},
            'counters': [{
                'column': 'cnt', 'output_column': 'cnt_delta',
                'bit_width': 16, 'rollover_policy': 'wrap_unsigned', 'max_wrap_delta': 500,
            }],
        }
        table_out = self.root / 'out.csv'
        audit = diff_counters(req, table_out, base=self.root)
        _, rows = _read_csv_dicts(table_out)
        self.assertEqual([r['cnt_delta'] for r in rows], ['46', '19990', ''])
        self.assertEqual(audit['diagnostics']['counter_rollovers']['count'], 1)
        self.assertEqual(audit['diagnostics']['counter_resets']['count'], 1)
        reset = audit['diagnostics']['counter_resets']['examples'][0]
        self.assertEqual(reset['source_rows'], [4, 5])
        self.assertEqual(reset['reason'], 'wrapped_delta_exceeds_max_wrap_delta')
        self.assertEqual(reset['wrapped_delta'], 45546)

    def test_time_gaps_reversals_duplicates_and_missing_time(self):
        src = self.root / 'breaks.csv'
        src.write_text(
            'dev,t,bytes\n'
            'a,0,100\n'     # row 2: anchor
            'a,1,200\n'     # row 3: valid [0, 1] -> delta 100
            'a,1,250\n'     # row 4: duplicate dt=0 -> break
            'a,0.5,50\n'    # row 5: reversal dt=-0.5 -> break
            'a,5.0,500\n'   # row 6: gap dt=4.5 > 2.0 -> break
            'a,6.0,620\n'   # row 7: valid [5, 6] -> delta 120
            'a,,700\n'      # row 8: missing time -> invalid + reset anchor
            'a,7.0,800\n'   # row 9: fresh anchor after missing time
            'a,8.0,950\n',  # row 10: valid [7, 8] -> delta 150
            encoding='utf-8',
        )
        req = {
            'schema_version': 1,
            'max_examples': 1,
            'source': {'path': src.name},
            'series_columns': ['dev'],
            'time': {'column': 't', 'scale': 1.0, 'max_gap_s': 2.0},
            'counters': [{'column': 'bytes', 'output_column': 'bytes_delta'}],
        }
        table_out = self.root / 'breaks_out.csv'
        audit = diff_counters(req, table_out, base=self.root)
        _, rows = _read_csv_dicts(table_out)

        self.assertEqual(len(rows), 3)
        self.assertEqual(
            [(r['interval_start_s'], r['interval_end_s'], r['start_source_row'], r['end_source_row'], r['bytes_delta'])
             for r in rows],
            [
                ('0', '1', '2', '3', '100'),
                ('5', '6', '6', '7', '120'),
                ('7', '8', '9', '10', '150'),
            ],
        )
        # Exact totals are preserved even when examples are capped by max_examples=1.
        self.assertEqual(audit['diagnostics']['time_reversals']['count'], 2)
        self.assertEqual(len(audit['diagnostics']['time_reversals']['examples']), 1)
        self.assertEqual(audit['diagnostics']['time_reversals']['examples'][0]['source_rows'], [3, 4])
        self.assertEqual(audit['diagnostics']['time_reversals']['examples'][0]['kind'], 'duplicate_time')
        self.assertEqual(audit['diagnostics']['time_gaps']['count'], 1)
        self.assertEqual(audit['diagnostics']['time_gaps']['examples'][0]['source_rows'], [5, 6])
        self.assertEqual(audit['diagnostics']['invalid_values']['count'], 1)
        self.assertEqual(audit['diagnostics']['invalid_values']['examples'][0]['source_row'], 8)
        self.assertEqual(audit['diagnostics']['invalid_values']['examples'][0]['reason'], 'missing_or_invalid_time')

    def test_invalid_unsigned_counter_values_marked_missing_never_wrapped(self):
        src = self.root / 'bad_vals.csv'
        src.write_text(
            'dev,t,cnt\n'
            'a,0,10\n'
            'a,1,65536\n'   # out of 16-bit unsigned range
            'a,2,12.5\n'    # non-integer under wrap_unsigned
            'a,3,-5\n'      # negative
            'a,4,20\n'      # valid anchor
            'a,5,35\n',     # valid delta 15
            encoding='utf-8',
        )
        req = {
            'schema_version': 1,
            'source': {'path': src.name},
            'series_columns': ['dev'],
            'time': {'column': 't', 'scale': 1.0, 'max_gap_s': 2.0},
            'counters': [{
                'column': 'cnt', 'output_column': 'cnt_delta',
                'bit_width': 16, 'rollover_policy': 'wrap_unsigned',
            }],
        }
        table_out = self.root / 'out.csv'
        audit = diff_counters(req, table_out, base=self.root)
        _, rows = _read_csv_dicts(table_out)
        self.assertEqual([r['cnt_delta'] for r in rows], ['', '', '', '', '15'])
        reasons = [e['reason'] for e in audit['diagnostics']['invalid_values']['examples']]
        self.assertEqual(reasons, ['out_of_unsigned_range', 'non_integer_unsigned_counter', 'negative_counter'])
        self.assertEqual(audit['per_counter']['cnt_delta']['missing_deltas'], 4)
        self.assertEqual(audit['per_counter']['cnt_delta']['valid_deltas'], 1)

    def test_unknown_or_blank_series_identity_rejected(self):
        for bad_id in ('', 'unknown', 'N/A'):
            with self.subTest(bad_id=bad_id):
                src = self.root / 'bad_series.csv'
                src.write_text(f'dev,t,c\n{bad_id},0,1\n', encoding='utf-8')
                req = {
                    'schema_version': 1,
                    'source': {'path': src.name},
                    'series_columns': ['dev'],
                    'time': {'column': 't', 'scale': 1.0, 'max_gap_s': 2.0},
                    'counters': [{'column': 'c', 'output_column': 'c_delta'}],
                }
                with self.assertRaisesRegex(ValueError, 'series identity'):
                    diff_counters(req, self.root / 'out.csv', base=self.root)

    def test_gb18030_where_field_profile_and_path_base(self):
        raw_dir = self.root / 'raw'
        cfg_dir = self.root / 'cfg'
        raw_dir.mkdir()
        cfg_dir.mkdir()

        src = raw_dir / 'sle_cnt.csv'
        src.write_bytes((
            '设备,时间,发送字节,状态\n'
            '星闪A,0,100,正常\n'
            '星闪B,0,500,正常\n'
            '星闪A,1,999999,异常\n'
            '星闪A,2,220,正常\n'
            '星闪A,3,300,正常\n'
        ).encode('gb18030'))

        ref = cfg_dir / 'ref.json'
        prof = cfg_dir / 'profile.json'
        write_json(ref, {'missing': '999999 indicates counter unavailable'})
        write_json(prof, {
            'schema_version': 1, 'id': 'sle_cnt', 'applicability': 'Synthetic SLE counter export',
            'references': [{'id': 'r1', 'path': ref.name, 'sha256': sha256(ref)}],
            'fields': [{
                'id': 'tx_bytes', 'columns': ['发送字节'], 'meaning': 'Cumulative TX bytes',
                'unit': 'bytes', 'kind': 'counter', 'direction': 'ul', 'time_support': 'point',
                'limitations': [], 'missing_values': ['999999'],
                'references': [{'id': 'r1', 'locator': '/missing'}],
            }],
        })
        req = {
            'schema_version': 1,
            'source': {
                'path': '../raw/sle_cnt.csv',
                'encoding': 'gb18030',
                'where': {'设备': ['星闪A']},
                'field_profile': {'path': prof.name, 'sha256': sha256(prof)},
            },
            'series_columns': ['设备'],
            'time': {'column': '时间', 'scale': 1.0, 'max_gap_s': 2.0},
            'counters': [{'column': '发送字节', 'output_column': 'tx_delta'}],
            'carry_columns': ['状态'],
        }
        table_out = cfg_dir / 'out.csv'
        audit = diff_counters(req, table_out, base=cfg_dir)
        _, rows = _read_csv_dicts(table_out)
        self.assertEqual(audit['source']['scanned_rows'], 5)
        self.assertEqual(audit['source']['selected_rows'], 4)
        self.assertEqual([r['tx_delta'] for r in rows], ['', '', '80'])
        self.assertEqual(rows[2]['状态'], '正常')
        self.assertEqual(audit['source']['field_profile']['bindings']['发送字节']['selected']['declared_missing'], 1)

        # Wrong encoding fails with actionable message.
        bad_req = {**req, 'source': {**req['source'], 'encoding': 'utf-8'}}
        with self.assertRaisesRegex(ValueError, 'source.encoding'):
            diff_counters(bad_req, cfg_dir / 'fail.csv', base=cfg_dir)

        # path_base='cwd' resolves source relative to cwd instead of request_dir.
        cwd_req = {
            **req,
            'path_base': 'cwd',
            'source': {
                'path': 'raw/sle_cnt.csv',
                'encoding': 'gb18030',
                'where': {'设备': ['星闪A']},
                'field_profile': {'path': 'cfg/profile.json', 'sha256': sha256(prof)},
            },
        }
        cwd_out = cfg_dir / 'cwd_out.csv'
        with patch.object(Path, 'cwd', return_value=self.root):
            cwd_audit = diff_counters(cwd_req, cwd_out, base=cfg_dir)
        self.assertEqual(cwd_audit['emitted_intervals'], 3)

        # audit_output colliding with field_profile or reference artifact fails before creating table_output.
        for protected in (prof, ref):
            blocked_csv = cfg_dir / f'blocked_{protected.stem}.csv'
            with self.assertRaisesRegex(ValueError, 'overwrite'):
                diff_counters(req, blocked_csv, base=cfg_dir, audit_output=protected)
            self.assertFalse(blocked_csv.exists())

    def test_8_bit_rollover_and_empty_or_single_row_table(self):
        src = self.root / 'u8.csv'
        src.write_text('dev,t,c8\na,0,250\na,1,5\na,2,256\n', encoding='utf-8')
        req = {
            'schema_version': 1,
            'source': {'path': src.name},
            'series_columns': ['dev'],
            'time': {'column': 't', 'scale': 1.0, 'max_gap_s': 2.0},
            'counters': [{'column': 'c8', 'output_column': 'c8_delta', 'bit_width': 8, 'rollover_policy': 'wrap_unsigned'}],
        }
        out_csv = self.root / 'u8_out.csv'
        audit = diff_counters(req, out_csv, base=self.root)
        _, rows = _read_csv_dicts(out_csv)
        self.assertEqual([r['c8_delta'] for r in rows], ['11', ''])
        self.assertEqual(audit['diagnostics']['counter_rollovers']['count'], 1)
        self.assertEqual(audit['diagnostics']['invalid_values']['examples'][0]['reason'], 'out_of_unsigned_range')

        # Header-only empty table emits valid header-only CSV with 0 intervals.
        empty_src = self.root / 'empty.csv'
        empty_src.write_text('dev,t,c8\n', encoding='utf-8')
        empty_out = self.root / 'empty_out.csv'
        empty_audit = diff_counters({**req, 'source': {'path': empty_src.name}}, empty_out, base=self.root)
        self.assertEqual(empty_audit['emitted_intervals'], 0)
        headers, erows = _read_csv_dicts(empty_out)
        self.assertEqual(erows, [])
        self.assertIn('c8_delta', headers)

    def test_cli_provenance_output_protection_and_input_drift_rejection(self):
        src = self.root / 'src.csv'
        src.write_text('dev,t,c\na,0,10\na,1,25\n', encoding='utf-8')
        req_path = self.root / 'req.json'
        write_json(req_path, {
            'schema_version': 1,
            'source': {'path': src.name},
            'series_columns': ['dev'],
            'time': {'column': 't', 'scale': 1.0, 'max_gap_s': 2.0},
            'counters': [{'column': 'c', 'output_column': 'c_delta'}],
        })
        table_out = self.root / 'out.csv'
        audit_out = self.root / 'audit.json'
        proc = subprocess.run(
            [sys.executable, '-B', str(TOOLS / 'diff_counters.py'),
             '--request', str(req_path), '--table-output', str(table_out), '--output', str(audit_out)],
            cwd=self.root, capture_output=True, text=True, encoding='utf-8',
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        audit = read_json(audit_out)
        self.assertTrue(audit['inputs_unchanged'])
        self.assertEqual(audit['table_output']['sha256'], sha256(table_out))
        self.assertEqual(audit['provenance']['request']['sha256'], sha256(req_path))

        # Cannot overwrite input CSV or request JSON.
        with patch.object(sys, 'argv', ['diff_counters.py', '--request', str(req_path),
                                        '--table-output', str(src), '--output', str(self.root / 'a2.json')]):
            with self.assertRaisesRegex(ValueError, 'overwrite'):
                main()
        with patch.object(sys, 'argv', ['diff_counters.py', '--request', str(req_path),
                                        '--table-output', str(self.root / 't2.csv'), '--output', str(req_path)]):
            with self.assertRaisesRegex(ValueError, 'overwrite'):
                main()

        # Input drift mid-execution must fail and publish neither CSV nor JSON.
        drift_csv = self.root / 'drift.csv'
        drift_audit = self.root / 'drift.json'
        orig_rows = dc_mod.SourceSelection.rows

        def mutating_rows(self_sel, required):
            for item in orig_rows(self_sel, required):
                yield item
            src.write_text('dev,t,c\na,0,10\na,1,999\n', encoding='utf-8')

        with patch.object(dc_mod.SourceSelection, 'rows', mutating_rows):
            with patch.object(sys, 'argv', ['diff_counters.py', '--request', str(req_path),
                                            '--table-output', str(drift_csv), '--output', str(drift_audit)]):
                with self.assertRaisesRegex(ValueError, 'changed during counter differencing'):
                    main()
        self.assertFalse(drift_csv.exists())
        self.assertFalse(drift_audit.exists())

    def test_schema_validation_and_template_rejected_unedited(self):
        template = read_json(ASSETS / 'counter_diff_request.template.json')
        with self.assertRaises(ValueError):
            diff_counters(template, self.root / 'out.csv', base=self.root)

        base_req = {
            'schema_version': 1,
            'source': {'path': 'a.csv'},
            'series_columns': ['dev'],
            'time': {'column': 't', 'scale': 1.0, 'max_gap_s': 2.0},
            'counters': [{'column': 'c', 'output_column': 'c_delta'}],
        }
        bad_cases = [
            {**base_req, 'schema_version': 2},
            {**base_req, 'unknown_key': 1},
            {**base_req, 'counters': [{'column': 'c', 'output_column': 'c_delta', 'rollover_policy': 'wrap_unsigned'}]},
            {**base_req, 'counters': [{'column': 'c', 'output_column': 'c_delta', 'rollover_policy': 'wrap_unsigned', 'bit_width': 24}]},
            {**base_req, 'counters': [{'column': 'c', 'output_column': 'c_delta', 'max_wrap_delta': 10}]},
            {**base_req, 'counters': [{'column': 'c', 'output_column': 'dt_s'}]},
            {**base_req, 'carry_columns': ['dev']},
        ]
        for bad in bad_cases:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                diff_counters(bad, self.root / 'out.csv', base=self.root)


if __name__ == '__main__':
    unittest.main()
