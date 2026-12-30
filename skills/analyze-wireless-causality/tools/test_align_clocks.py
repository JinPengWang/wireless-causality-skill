"""Unit tests for linear clock alignment with outward uncertainty rounding (tools/align_clocks.py)."""
import csv
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import openpyxl

import align_clocks as ac_mod
from align_clocks import align_clocks, main
from common import read_json, sha256, write_json
from control_log import build as build_control_log


TOOLS = Path(__file__).resolve().parent
ASSETS = TOOLS.parent / 'assets'


def _read_csv_dicts(path):
    with Path(path).open('r', encoding='utf-8', newline='') as stream:
        reader = csv.DictReader(stream)
        return reader.fieldnames, list(reader)


class AlignClocksTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_normal_drift_ppm_and_scale_equivalence(self):
        src = self.root / 'events.csv'
        src.write_text(
            'unit,ev,ts_ms\n'
            'u1,start,10000\n'
            'u1,mid,20000\n'
            'u1,end,110000\n',
            encoding='utf-8',
        )
        req_ppm = {
            'schema_version': 1,
            'source': {'path': src.name},
            'time_column': 'ts_ms',
            'source_time_scale': 0.001,
            'transform': {
                'source_clock_id': 'mcu_rtc',
                'target_clock_id': 'host_mono',
                'offset_s': 100.5,
                'drift_ppm': 50.0,
                't_ref_s': 10.0,
                'base_uncertainty_s': 0.002,
                'drift_uncertainty_ppm': 10.0,
                'anchor_evidence': 'GPIO sync pulse table sync_anchors.csv rows 2-5',
            },
        }
        out_ppm = self.root / 'aligned_ppm.csv'
        audit_ppm = align_clocks(req_ppm, out_ppm, base=self.root)
        headers, rows_ppm = _read_csv_dicts(out_ppm)

        self.assertEqual(
            headers,
            ['unit', 'ev', 'ts_ms', 'source_row', 'target_clock_id',
             'aligned_time_s', 'aligned_time_lo_s', 'aligned_time_hi_s'],
        )
        # t_src = 10, 20, 110; delta_ref = 0, 10, 100; scale = 1.00005
        # t_aligned = 100.5, 110.5005, 200.505
        # u = 0.002, 0.0021, 0.003
        self.assertEqual([r['aligned_time_s'] for r in rows_ppm], ['100.5', '110.5005', '200.505'])
        self.assertEqual([r['source_row'] for r in rows_ppm], ['2', '3', '4'])
        self.assertTrue(all(r['target_clock_id'] == 'host_mono' for r in rows_ppm))
        self.assertAlmostEqual(float(rows_ppm[0]['aligned_time_lo_s']), 100.498)
        self.assertAlmostEqual(float(rows_ppm[0]['aligned_time_hi_s']), 100.502)
        self.assertAlmostEqual(float(rows_ppm[2]['aligned_time_lo_s']), 200.502)
        self.assertAlmostEqual(float(rows_ppm[2]['aligned_time_hi_s']), 200.508)
        self.assertAlmostEqual(audit_ppm['uncertainty_summary_s']['min_half_width_s'], 0.002)
        self.assertAlmostEqual(audit_ppm['uncertainty_summary_s']['max_half_width_s'], 0.003)
        self.assertEqual(audit_ppm['invalid_time_rows']['count'], 0)

        # Equivalent transform expressed via scale instead of drift_ppm.
        req_scale = {
            **req_ppm,
            'transform': {k: v for k, v in req_ppm['transform'].items() if k != 'drift_ppm'} | {'scale': 1.00005},
        }
        out_scale = self.root / 'aligned_scale.csv'
        align_clocks(req_scale, out_scale, base=self.root)
        _, rows_scale = _read_csv_dicts(out_scale)
        self.assertEqual(rows_ppm, rows_scale)

    def test_symmetric_uncertainty_before_t_ref_and_default_unit_scale(self):
        src = self.root / 'sym.csv'
        src.write_text('id,t\nbefore,5\nat_ref,10\nafter,15\n', encoding='utf-8')
        req = {
            'schema_version': 1,
            'source': {'path': src.name},
            'time_column': 't',
            'source_time_scale': 1.0,
            'transform': {
                'source_clock_id': 'c_src',
                'target_clock_id': 'c_dst',
                'offset_s': 20.0,
                't_ref_s': 10.0,
                'base_uncertainty_s': 0.001,
                'drift_uncertainty_ppm': 100.0,
                'anchor_evidence': 'Mid-run hardware sync pulse',
            },
        }
        out_csv = self.root / 'sym_out.csv'
        audit = align_clocks(req, out_csv, base=self.root)
        _, rows = _read_csv_dicts(out_csv)
        # Default scale=1.0 -> aligned times are 15, 20, 25; u = 0.0015, 0.001, 0.0015.
        self.assertEqual([r['aligned_time_s'] for r in rows], ['15', '20', '25'])
        self.assertAlmostEqual(float(rows[0]['aligned_time_hi_s']) - float(rows[0]['aligned_time_lo_s']), 0.003)
        self.assertAlmostEqual(float(rows[1]['aligned_time_hi_s']) - float(rows[1]['aligned_time_lo_s']), 0.002)
        self.assertAlmostEqual(float(rows[2]['aligned_time_hi_s']) - float(rows[2]['aligned_time_lo_s']), 0.003)
        self.assertAlmostEqual(audit['uncertainty_summary_s']['min_half_width_s'], 0.001)
        self.assertAlmostEqual(audit['uncertainty_summary_s']['max_half_width_s'], 0.0015)

        # path_base='cwd' and all-invalid table returns None uncertainty bounds.
        sub = self.root / 'sub'
        sub.mkdir()
        all_bad = sub / 'bad_only.csv'
        all_bad.write_text('id,t\nx,oops\n', encoding='utf-8')
        bad_out = self.root / 'bad_only_out.csv'
        with patch.object(Path, 'cwd', return_value=self.root):
            bad_audit = align_clocks(
                {**req, 'path_base': 'cwd', 'source': {'path': 'sub/bad_only.csv'}},
                bad_out,
                base=sub,
            )
        self.assertEqual(bad_audit['source']['valid_time_rows'], 0)
        self.assertIsNone(bad_audit['uncertainty_summary_s']['min_half_width_s'])
        self.assertIsNone(bad_audit['aligned_time_range_s']['min_lo_s'])

    def test_decimal_uncertainty_outward_rounding_never_narrows(self):
        src = self.root / 'ns_clock.csv'
        src.write_text(
            'id,ts_ns\n'
            'pos,1700000000000000001\n'
            'neg,-1700000000000000001\n',
            encoding='utf-8',
        )
        req = {
            'schema_version': 1,
            'source': {'path': src.name},
            'time_column': 'ts_ns',
            'source_time_scale': 1e-9,
            'transform': {
                'source_clock_id': 'ptp_nic',
                'target_clock_id': 'tai_ref',
                'offset_s': 0.0,
                'base_uncertainty_s': 0.0,
                'anchor_evidence': 'PTP hardware 1PPS calibration log ptp.log lines 10-20',
            },
        }
        out_csv = self.root / 'out_ns.csv'
        align_clocks(req, out_csv, base=self.root)
        _, rows = _read_csv_dicts(out_csv)

        for row, exact in zip(rows, [Decimal('1700000000.000000001'), Decimal('-1700000000.000000001')]):
            lo = Decimal(row['aligned_time_lo_s'])
            hi = Decimal(row['aligned_time_hi_s'])
            center = Decimal(row['aligned_time_s'])
            self.assertEqual(center, exact)
            self.assertLessEqual(lo, exact)
            self.assertGreaterEqual(hi, exact)
            self.assertLess(lo, hi)

        # Tiny sub-ULP uncertainty at large epoch must also round outward strictly.
        src2 = self.root / 'sub_ulp.csv'
        src2.write_text('id,ts\np1,0\n', encoding='utf-8')
        req2 = {
            'schema_version': 1,
            'source': {'path': src2.name},
            'time_column': 'ts',
            'source_time_scale': 1.0,
            'transform': {
                'source_clock_id': 'mcu',
                'target_clock_id': 'epoch_s',
                'offset_s': 1700000000.0,
                'base_uncertainty_s': 1e-12,
                'anchor_evidence': 'Sub-ULP bound verification fixture',
            },
        }
        out_sub = self.root / 'out_sub.csv'
        align_clocks(req2, out_sub, base=self.root)
        _, rows2 = _read_csv_dicts(out_sub)
        lo_exact = Decimal('1700000000') - Decimal('1e-12')
        hi_exact = Decimal('1700000000') + Decimal('1e-12')
        self.assertLessEqual(Decimal(rows2[0]['aligned_time_lo_s']), lo_exact)
        self.assertGreaterEqual(Decimal(rows2[0]['aligned_time_hi_s']), hi_exact)

    def test_invalid_time_rows_preserved_never_dropped(self):
        src = self.root / 'mixed_times.csv'
        src.write_text(
            'id,ts,note\n'
            'r1,100,ok\n'
            'r2,,blank\n'
            'r3,NaN,nan_val\n'
            'r4,bad_str,corrupt\n'
            'r5,200,ok2\n',
            encoding='utf-8',
        )
        req = {
            'schema_version': 1,
            'max_examples': 2,
            'source': {'path': src.name},
            'time_column': 'ts',
            'source_time_scale': 0.01,
            'transform': {
                'source_clock_id': 'dev_clk',
                'target_clock_id': 'ref_clk',
                'offset_s': 5.0,
                'base_uncertainty_s': 0.05,
                'anchor_evidence': 'Reviewed ping-pong echo anchor log',
            },
        }
        out_csv = self.root / 'preserved.csv'
        audit = align_clocks(req, out_csv, base=self.root)
        _, rows = _read_csv_dicts(out_csv)

        self.assertEqual(len(rows), 5)
        self.assertEqual([r['id'] for r in rows], ['r1', 'r2', 'r3', 'r4', 'r5'])
        self.assertEqual([r['note'] for r in rows], ['ok', 'blank', 'nan_val', 'corrupt', 'ok2'])
        self.assertEqual(rows[0]['aligned_time_s'], '6')
        for idx in (1, 2, 3):
            self.assertEqual(rows[idx]['aligned_time_s'], '')
            self.assertEqual(rows[idx]['aligned_time_lo_s'], '')
            self.assertEqual(rows[idx]['aligned_time_hi_s'], '')
            self.assertEqual(rows[idx]['target_clock_id'], 'ref_clk')
        self.assertEqual(rows[4]['aligned_time_s'], '7')
        self.assertEqual(audit['source']['scanned_rows'], 5)
        self.assertEqual(audit['source']['valid_time_rows'], 2)
        self.assertEqual(audit['invalid_time_rows']['count'], 3)
        self.assertEqual(len(audit['invalid_time_rows']['examples']), 2)
        self.assertEqual([e['source_row'] for e in audit['invalid_time_rows']['examples']], [3, 4])

    def test_control_log_consumes_aligned_bounds(self):
        src = self.root / 'ctrl.csv'
        src.write_text(
            'unit,ep,ctrl,code,tick_ms\n'
            'u1,e1,rate_ctrl,Q,1000\n'
            'u1,e1,rate_ctrl,X,1050\n',
            encoding='utf-8',
        )
        req = {
            'schema_version': 1,
            'source': {'path': src.name},
            'time_column': 'tick_ms',
            'source_time_scale': 0.001,
            'transform': {
                'source_clock_id': 'fw_clk',
                'target_clock_id': 'common_clk',
                'offset_s': 10.0,
                'base_uncertainty_s': 0.002,
                'anchor_evidence': 'Hardware beacon alignment anchor',
            },
        }
        aligned = self.root / 'ctrl_aligned.csv'
        align_clocks(req, aligned, base=self.root)
        ctrl_data = build_control_log({
            'schema_version': 1,
            'sources': [{
                'path': aligned.name,
                'columns': {
                    'unit_id': 'unit', 'episode_id': 'ep', 'control': 'ctrl', 'event': 'code',
                    'time_lo': 'aligned_time_lo_s', 'time_hi': 'aligned_time_hi_s',
                    'clock_id': 'target_clock_id',
                },
                'time_unit': 's',
                'uncertainty': 0,
                'stage_map': {'Q': 'eligible', 'X': 'effective'},
                'mapping_basis': 'Aligned via align_clocks.py from reviewed hardware beacon anchor',
            }],
        }, base=self.root)
        marks = ctrl_data['episodes'][0]['marks']
        self.assertEqual(marks['eligible']['clock_id'], 'common_clk')
        self.assertEqual(marks['eligible']['bounds_s'], [10.998, 11.002])
        self.assertEqual(marks['effective']['bounds_s'], [11.048, 11.052])

    def test_gb18030_xlsx_and_path_base(self):
        raw_dir = self.root / 'raw'
        cfg_dir = self.root / 'cfg'
        raw_dir.mkdir()
        cfg_dir.mkdir()

        gbk_csv = raw_dir / 'cn_clock.csv'
        gbk_csv.write_bytes('设备,时间戳\n星闪主机,500\n'.encode('gb18030'))
        req = {
            'schema_version': 1,
            'source': {'path': '../raw/cn_clock.csv', 'encoding': 'gb18030'},
            'time_column': '时间戳',
            'source_time_scale': 0.001,
            'transform': {
                'source_clock_id': 'sle_host',
                'target_clock_id': 'sniffer',
                'offset_s': 2.0,
                'base_uncertainty_s': 0.001,
                'anchor_evidence': 'Over-the-air beacon frame #102 timestamp match',
            },
        }
        out_gbk = cfg_dir / 'gbk_out.csv'
        align_clocks(req, out_gbk, base=cfg_dir)
        _, rows = _read_csv_dicts(out_gbk)
        self.assertEqual(rows[0]['设备'], '星闪主机')
        self.assertEqual(rows[0]['aligned_time_s'], '2.5')

        # Multi-sheet XLSX with header_row=2.
        wb = openpyxl.Workbook()
        ws = wb.create_sheet('Telemetry')
        ws.append(['Metadata banner'])
        ws.append(['node', 'ticks'])
        ws.append(['n1', 100])
        xlsx_path = raw_dir / 'clk.xlsx'
        wb.save(xlsx_path)
        wb.close()
        req_xlsx = {
            **req,
            'source': {'path': '../raw/clk.xlsx', 'sheet': 'Telemetry', 'header_row': 2},
            'time_column': 'ticks',
        }
        out_xlsx = cfg_dir / 'xlsx_out.csv'
        align_clocks(req_xlsx, out_xlsx, base=cfg_dir)
        _, xrows = _read_csv_dicts(out_xlsx)
        self.assertEqual(xrows[0]['source_row'], '3')
        self.assertEqual(xrows[0]['aligned_time_s'], '2.1')

    def test_rejects_invalid_transforms_placeholders_and_column_collisions(self):
        src = self.root / 'valid.csv'
        src.write_text('t,v\n1,2\n', encoding='utf-8')
        good_transform = {
            'source_clock_id': 'c1',
            'target_clock_id': 'c2',
            'offset_s': 0.0,
            'base_uncertainty_s': 0.001,
            'anchor_evidence': 'Verified sync pulse log',
        }
        base_req = {
            'schema_version': 1,
            'source': {'path': src.name},
            'time_column': 't',
            'source_time_scale': 1.0,
            'transform': good_transform,
        }
        bad_transforms = [
            {**good_transform, 'scale': 1.0, 'drift_ppm': 0.0},
            {**good_transform, 'scale': 0.0},
            {**good_transform, 'drift_ppm': -1000000.0},
            {**good_transform, 'base_uncertainty_s': -0.001},
            {**good_transform, 'drift_uncertainty_ppm': -1.0},
            {**good_transform, 'anchor_evidence': 'REPLACE_ME'},
            {**good_transform, 'anchor_evidence': 'TODO'},
            {**good_transform, 'anchor_evidence': 'unknown'},
            {**good_transform, 'anchor_evidence': '   '},
            {**good_transform, 'source_clock_id': 'unknown'},
            {**good_transform, 'target_clock_id': 'TBD'},
        ]
        for bad_t in bad_transforms:
            with self.subTest(bad_t=bad_t), self.assertRaises(ValueError):
                align_clocks({**base_req, 'transform': bad_t}, self.root / 'out.csv', base=self.root)

        # Output column collision with input table must be rejected.
        collide_src = self.root / 'collide.csv'
        collide_src.write_text('t,aligned_time_s\n1,2\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'collide'):
            align_clocks({**base_req, 'source': {'path': collide_src.name}}, self.root / 'out.csv', base=self.root)

        # Template is valid JSON and fails unedited.
        template = read_json(ASSETS / 'clock_align_request.template.json')
        with self.assertRaises(ValueError):
            align_clocks(template, self.root / 'out.csv', base=self.root)

    def test_cli_provenance_output_protection_and_input_drift_rejection(self):
        src = self.root / 'src.csv'
        src.write_text('t,v\n10,1\n20,2\n', encoding='utf-8')
        req_path = self.root / 'req.json'
        write_json(req_path, {
            'schema_version': 1,
            'source': {'path': src.name},
            'time_column': 't',
            'source_time_scale': 1.0,
            'transform': {
                'source_clock_id': 'clk_a',
                'target_clock_id': 'clk_b',
                'offset_s': 1.0,
                'base_uncertainty_s': 0.01,
                'anchor_evidence': 'Reviewed common beacon #7',
            },
        })
        table_out = self.root / 'aligned.csv'
        audit_out = self.root / 'audit.json'
        proc = subprocess.run(
            [sys.executable, '-B', str(TOOLS / 'align_clocks.py'),
             '--request', str(req_path), '--table-output', str(table_out), '--output', str(audit_out)],
            cwd=self.root, capture_output=True, text=True, encoding='utf-8',
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        audit = read_json(audit_out)
        self.assertTrue(audit['inputs_unchanged'])
        self.assertEqual(audit['source']['sha256'], sha256(src))
        self.assertEqual(audit['table_output']['sha256'], sha256(table_out))
        self.assertEqual(audit['transform']['anchor_evidence'], 'Reviewed common beacon #7')
        self.assertEqual(audit['provenance']['request']['sha256'], sha256(req_path))

        # Cannot overwrite input CSV or request JSON.
        with patch.object(sys, 'argv', ['align_clocks.py', '--request', str(req_path),
                                        '--table-output', str(src), '--output', str(self.root / 'a2.json')]):
            with self.assertRaisesRegex(ValueError, 'overwrite'):
                main()
        with patch.object(sys, 'argv', ['align_clocks.py', '--request', str(req_path),
                                        '--table-output', str(self.root / 't2.csv'), '--output', str(req_path)]):
            with self.assertRaisesRegex(ValueError, 'overwrite'):
                main()

        # Input file drift mid-run must reject and publish neither CSV nor JSON.
        drift_csv = self.root / 'drift.csv'
        drift_audit = self.root / 'drift.json'
        orig_table_rows = ac_mod.table_rows

        def mutating_table_rows(*args, **kwargs):
            for item in orig_table_rows(*args, **kwargs):
                yield item
            src.write_text('t,v\n10,1\n999,2\n', encoding='utf-8')

        with patch.object(ac_mod, 'table_rows', mutating_table_rows):
            with patch.object(sys, 'argv', ['align_clocks.py', '--request', str(req_path),
                                            '--table-output', str(drift_csv), '--output', str(drift_audit)]):
                with self.assertRaisesRegex(ValueError, 'changed during clock alignment'):
                    main()
        self.assertFalse(drift_csv.exists())
        self.assertFalse(drift_audit.exists())


if __name__ == '__main__':
    unittest.main()
