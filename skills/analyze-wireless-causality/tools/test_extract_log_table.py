"""Unit tests for streaming regex log extraction (tools/extract_log_table.py)."""
import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import extract_log_table as elt_mod
from common import read_json, sha256, write_json
from extract_log_table import extract_log_table, main


TOOLS = Path(__file__).resolve().parent
ASSETS = TOOLS.parent / 'assets'


def _read_csv_dicts(path):
    with Path(path).open('r', encoding='utf-8', newline='') as stream:
        reader = csv.DictReader(stream)
        return reader.fieldnames, list(reader)


class ExtractLogTableTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_single_pattern_all_field_types_and_exact_time_parsing(self):
        log = self.root / 'fw.log'
        log.write_text(
            'BOOT banner\n'
            't_mm=01:23.456 t_hh=01:02:03.456 hdl=0x1A2b cnt=-42 rssi=-72.50 tag=SLE_OK\n'
            't_mm=120:05 t_hh=25:00:00.25 hdl=ff cnt=+7 rssi=1e-3 tag=SLE_RECOVERY\n'
            't_mm=00:00.000 t_hh=00:00:00 hdl=0X0 cnt=0 rssi=-0.0 tag=IDLE\n',
            encoding='utf-8',
        )
        req = {
            'schema_version': 1,
            'source': {'path': log.name},
            'pattern': (
                r't_mm=(?P<mm>\S+)\s+t_hh=(?P<hh>\S+)\s+hdl=(?P<hdl>\S+)\s+'
                r'cnt=(?P<cnt>\S+)\s+rssi=(?P<rssi>\S+)\s+tag=(?P<tag>\S+)'
            ),
            'fields': [
                {'name': 'mm', 'type': 'mm_ss_s'},
                {'name': 'hh', 'type': 'hh_mm_ss'},
                {'name': 'hdl', 'type': 'hex_int'},
                {'name': 'cnt', 'type': 'int'},
                {'name': 'rssi', 'type': 'float'},
                {'name': 'tag', 'type': 'str'},
            ],
        }
        out_csv = self.root / 'extracted.csv'
        audit = extract_log_table(req, out_csv, base=self.root)
        headers, rows = _read_csv_dicts(out_csv)

        self.assertFalse(audit['multi_pattern'])
        self.assertEqual(headers, ['source_line', 'mm', 'hh', 'hdl', 'cnt', 'rssi', 'tag'])
        self.assertEqual(rows, [
            {'source_line': '2', 'mm': '83.456', 'hh': '3723.456', 'hdl': '6699', 'cnt': '-42', 'rssi': '-72.5', 'tag': 'SLE_OK'},
            {'source_line': '3', 'mm': '7205', 'hh': '90000.25', 'hdl': '255', 'cnt': '7', 'rssi': '0.001', 'tag': 'SLE_RECOVERY'},
            {'source_line': '4', 'mm': '0', 'hh': '0', 'hdl': '0', 'cnt': '0', 'rssi': '0', 'tag': 'IDLE'},
        ])
        self.assertEqual(audit['total_lines'], 4)
        self.assertEqual(audit['matched_lines'], 3)
        self.assertEqual(audit['emitted_rows'], 3)
        self.assertEqual(audit['unmatched_lines'], 1)
        self.assertEqual(audit['unmatched_examples'], [1])
        self.assertEqual(audit['parse_error_lines'], 0)

    def test_multi_pattern_rules_per_rule_counts_and_optional_groups(self):
        log = self.root / 'multi.log'
        log.write_text(
            '[00:01.500] TX hdl=0x10 bytes=1280\n'
            '[00:02.000] FLUSH hdl=0x10 reason=timeout\n'
            'noise line ignored\n'
            '[00:02.250] TX hdl=0x10 bytes=2560\n',
            encoding='utf-8',
        )
        req = {
            'schema_version': 1,
            'source': {'path': log.name},
            'pattern': [
                {'rule_id': 'tx_stat', 'pattern': r'^\[(?P<ts>\d+:\d{2}\.\d+)\]\s+TX\s+hdl=(?P<hdl>0x[0-9a-fA-F]+)\s+bytes=(?P<bytes>\d+)'},
                {'rule_id': 'flush_ev', 'pattern': r'^\[(?P<ts>\d+:\d{2}\.\d+)\]\s+FLUSH\s+hdl=(?P<hdl>0x[0-9a-fA-F]+)\s+reason=(?P<reason>\w+)'},
            ],
            'fields': [
                {'name': 'ts', 'type': 'mm_ss_s'},
                {'name': 'hdl', 'type': 'hex_int'},
                {'name': 'bytes', 'type': 'int'},
                {'name': 'reason', 'type': 'str'},
            ],
        }
        out_csv = self.root / 'multi.csv'
        audit = extract_log_table(req, out_csv, base=self.root)
        headers, rows = _read_csv_dicts(out_csv)

        self.assertTrue(audit['multi_pattern'])
        self.assertEqual(headers, ['source_line', 'rule_id', 'ts', 'hdl', 'bytes', 'reason'])
        self.assertEqual(rows, [
            {'source_line': '1', 'rule_id': 'tx_stat', 'ts': '1.5', 'hdl': '16', 'bytes': '1280', 'reason': ''},
            {'source_line': '2', 'rule_id': 'flush_ev', 'ts': '2', 'hdl': '16', 'bytes': '', 'reason': 'timeout'},
            {'source_line': '4', 'rule_id': 'tx_stat', 'ts': '2.25', 'hdl': '16', 'bytes': '2560', 'reason': ''},
        ])
        self.assertEqual(audit['per_rule']['tx_stat'], {'matched_lines': 2, 'emitted_rows': 2, 'parse_error_lines': 0})
        self.assertEqual(audit['per_rule']['flush_ev'], {'matched_lines': 1, 'emitted_rows': 1, 'parse_error_lines': 0})
        self.assertEqual(audit['unmatched_lines'], 1)
        self.assertEqual(audit['unmatched_examples'], [3])

    def test_utf8_bom_crlf_optional_group_rule_precedence_and_pipeline(self):
        # UTF-8 BOM + Windows CRLF + optional capture group + end-to-end composition with align_clocks & diff_counters.
        from align_clocks import align_clocks
        from diff_counters import diff_counters

        log = self.root / 'bom_crlf.log'
        log.write_bytes(
            '\ufeff[00:01.000] SLE dev=A hdl=0x01 tx=65530 note=ok\r\n'
            '[00:02.000] SLE dev=A hdl=0x01 tx=5\r\n'.encode('utf-8')
        )
        req = {
            'schema_version': 1,
            'source': {'path': log.name},
            'pattern': r'^\[(?P<ts>\d+:\d{2}\.\d+)\]\s+SLE\s+dev=(?P<dev>\w+)\s+hdl=(?P<hdl>0x[0-9a-fA-F]+)\s+tx=(?P<tx>\d+)(?:\s+note=(?P<note>\w+))?$',
            'fields': [
                {'name': 'ts', 'type': 'mm_ss_s'},
                {'name': 'dev', 'type': 'str'},
                {'name': 'hdl', 'type': 'hex_int'},
                {'name': 'tx', 'type': 'int'},
                {'name': 'note', 'type': 'str'},
            ],
            'unmatched_policy': 'fail',
        }
        extracted = self.root / 'step1_extracted.csv'
        extract_log_table(req, extracted, base=self.root)
        _, s1 = _read_csv_dicts(extracted)
        self.assertEqual(s1[0], {'source_line': '1', 'ts': '1', 'dev': 'A', 'hdl': '1', 'tx': '65530', 'note': 'ok'})
        self.assertEqual(s1[1], {'source_line': '2', 'ts': '2', 'dev': 'A', 'hdl': '1', 'tx': '5', 'note': ''})

        aligned = self.root / 'step2_aligned.csv'
        align_clocks({
            'schema_version': 1,
            'source': {'path': extracted.name},
            'time_column': 'ts',
            'source_time_scale': 1.0,
            'transform': {
                'source_clock_id': 'sle_fw',
                'target_clock_id': 'host_ref',
                'offset_s': 10.0,
                'base_uncertainty_s': 0.005,
                'anchor_evidence': 'Serial sync pulse #1',
            },
        }, aligned, base=self.root)

        diffed = self.root / 'step3_diffed.csv'
        d_audit = diff_counters({
            'schema_version': 1,
            'source': {'path': aligned.name},
            'series_columns': ['dev', 'hdl'],
            'time': {'column': 'aligned_time_s', 'scale': 1.0, 'max_gap_s': 5.0},
            'counters': [{'column': 'tx', 'output_column': 'tx_delta', 'bit_width': 16, 'rollover_policy': 'wrap_unsigned'}],
            'carry_columns': ['aligned_time_lo_s', 'aligned_time_hi_s'],
        }, diffed, base=self.root)
        _, s3 = _read_csv_dicts(diffed)
        self.assertEqual(d_audit['diagnostics']['counter_rollovers']['count'], 1)
        self.assertEqual(s3[0]['tx_delta'], '11')
        self.assertEqual(s3[0]['interval_start_s'], '11')
        self.assertEqual(s3[0]['interval_end_s'], '12')

        # Overlapping multi-pattern rules: first rule in declared order wins, and path_base='cwd' works.
        overlap_log = self.root / 'overlap.log'
        overlap_log.write_text('EVENT code=42\n', encoding='utf-8')
        overlap_csv = self.root / 'overlap.csv'
        with patch.object(Path, 'cwd', return_value=self.root):
            ov_audit = extract_log_table({
                'schema_version': 1,
                'path_base': 'cwd',
                'source': {'path': 'overlap.log'},
                'pattern': [
                    {'rule_id': 'specific', 'pattern': r'^EVENT code=(?P<code>\d+)$'},
                    {'rule_id': 'generic', 'pattern': r'code=(?P<code>\d+)'},
                ],
                'fields': [{'name': 'code', 'type': 'int'}],
            }, overlap_csv, base=self.root / 'unused_dir')
        _, ov_rows = _read_csv_dicts(overlap_csv)
        self.assertEqual(ov_rows[0]['rule_id'], 'specific')
        self.assertEqual(ov_audit['per_rule']['specific']['matched_lines'], 1)
        self.assertEqual(ov_audit['per_rule']['generic']['matched_lines'], 0)

    def test_gb18030_chinese_firmware_log_and_encoding_guidance(self):
        log = self.root / 'hilog_cn.log'
        log.write_bytes((
            '系统启动完成\n'
            '[01:05.250] 星闪连接 handle=0x0a 状态=正常 rssi=-62.5\n'
            '[01:06.750] 星闪连接 handle=0x0a 状态=弱信号 rssi=-88.0\n'
        ).encode('gb18030'))
        req = {
            'schema_version': 1,
            'source': {'path': log.name, 'encoding': 'gb18030'},
            'pattern': r'^\[(?P<ts>\d+:\d{2}\.\d+)\]\s+星闪连接\s+handle=(?P<hdl>0x[0-9a-fA-F]+)\s+状态=(?P<status>\S+)\s+rssi=(?P<rssi>-?\d+(?:\.\d+)?)',
            'fields': [
                {'name': 'ts', 'type': 'mm_ss_s'},
                {'name': 'hdl', 'type': 'hex_int'},
                {'name': 'status', 'type': 'str'},
                {'name': 'rssi', 'type': 'float'},
            ],
        }
        out_csv = self.root / 'cn.csv'
        audit = extract_log_table(req, out_csv, base=self.root)
        _, rows = _read_csv_dicts(out_csv)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0], {'source_line': '2', 'ts': '65.25', 'hdl': '10', 'status': '正常', 'rssi': '-62.5'})
        self.assertEqual(rows[1], {'source_line': '3', 'ts': '66.75', 'hdl': '10', 'status': '弱信号', 'rssi': '-88'})
        self.assertEqual(audit['unmatched_lines'], 1)

        # Wrong default UTF-8 decoding gives an actionable encoding error.
        bad_req = {**req, 'source': {'path': log.name}}
        with self.assertRaisesRegex(ValueError, 'source.encoding'):
            extract_log_table(bad_req, self.root / 'bad.csv', base=self.root)

    def test_parse_errors_unmatched_fail_and_max_lines(self):
        log = self.root / 'errors.log'
        log.write_text(
            'ts=01:65.000 h=00:00:01 x=0x1 n=1 f=1.0\n'    # line 1: bad mm_ss_s (SS=65)
            'ts=01:05.000 h=00:60:01 x=0x1 n=1 f=1.0\n'    # line 2: bad hh_mm_ss (MM=60)
            'ts=01:05.000 h=00:00:01 x=0xZZ n=1 f=1.0\n'   # line 3: bad hex_int
            'ts=01:05.000 h=00:00:01 x=0x1 n=1.5 f=1.0\n'  # line 4: bad int
            'ts=01:05.000 h=00:00:01 x=0x1 n=1 f=NaN\n'    # line 5: bad float
            'ts=01:05.000 h=00:00:01 x=0x10 n=9 f=2.5\n',  # line 6: valid
            encoding='utf-8',
        )
        req = {
            'schema_version': 1,
            'max_examples': 3,
            'source': {'path': log.name},
            'pattern': r'ts=(?P<ts>\S+)\s+h=(?P<h>\S+)\s+x=(?P<x>\S+)\s+n=(?P<n>\S+)\s+f=(?P<f>\S+)',
            'fields': [
                {'name': 'ts', 'type': 'mm_ss_s'},
                {'name': 'h', 'type': 'hh_mm_ss'},
                {'name': 'x', 'type': 'hex_int'},
                {'name': 'n', 'type': 'int'},
                {'name': 'f', 'type': 'float'},
            ],
        }
        out_csv = self.root / 'err_out.csv'
        audit = extract_log_table(req, out_csv, base=self.root)
        _, rows = _read_csv_dicts(out_csv)

        self.assertEqual(audit['total_lines'], 6)
        self.assertEqual(audit['matched_lines'], 6)
        self.assertEqual(audit['parse_error_lines'], 5)
        self.assertEqual(audit['emitted_rows'], 1)
        self.assertEqual(len(audit['parse_error_examples']), 3)
        self.assertEqual([e['source_line'] for e in audit['parse_error_examples']], [1, 2, 3])
        self.assertEqual([e['field'] for e in audit['parse_error_examples']], ['ts', 'h', 'x'])
        self.assertEqual(rows, [{'source_line': '6', 'ts': '65', 'h': '1', 'x': '16', 'n': '9', 'f': '2.5'}])

        # max_lines truncation vs exact boundary.
        out_trunc = self.root / 'trunc.csv'
        audit_trunc = extract_log_table({**req, 'source': {'path': log.name, 'max_lines': 3}}, out_trunc, base=self.root)
        self.assertEqual(audit_trunc['total_lines'], 3)
        self.assertTrue(audit_trunc['source']['truncated_at_max_lines'])

        out_exact = self.root / 'exact.csv'
        audit_exact = extract_log_table({**req, 'source': {'path': log.name, 'max_lines': 6}}, out_exact, base=self.root)
        self.assertEqual(audit_exact['total_lines'], 6)
        self.assertFalse(audit_exact['source']['truncated_at_max_lines'])

        # unmatched_policy="fail" rejects and creates no CSV.
        unmatched_log = self.root / 'unmatched.log'
        unmatched_log.write_text('val=1\nBAD LINE\nval=2\n', encoding='utf-8')
        fail_csv = self.root / 'fail.csv'
        with self.assertRaisesRegex(ValueError, 'line 2'):
            extract_log_table({
                'schema_version': 1,
                'source': {'path': unmatched_log.name},
                'pattern': r'val=(?P<v>\d+)',
                'fields': [{'name': 'v', 'type': 'int'}],
                'unmatched_policy': 'fail',
            }, fail_csv, base=self.root)
        self.assertFalse(fail_csv.exists())

    def test_cli_path_base_provenance_output_protection_and_input_drift_rejection(self):
        logs_dir = self.root / 'logs'
        cfg_dir = self.root / 'cfg'
        logs_dir.mkdir()
        cfg_dir.mkdir()

        log = logs_dir / 'serial.log'
        log.write_text('00:01:02.500 val=10\n00:01:03.500 val=20\n', encoding='utf-8')
        req_path = cfg_dir / 'req.json'
        write_json(req_path, {
            'schema_version': 1,
            'source': {'path': '../logs/serial.log'},
            'pattern': r'^(?P<t>\d+:\d{2}:\d{2}\.\d+)\s+val=(?P<v>\d+)',
            'fields': [{'name': 't', 'type': 'hh_mm_ss'}, {'name': 'v', 'type': 'int'}],
        })
        table_out = cfg_dir / 'out.csv'
        audit_out = cfg_dir / 'audit.json'
        proc = subprocess.run(
            [sys.executable, '-B', str(TOOLS / 'extract_log_table.py'),
             '--request', str(req_path), '--table-output', str(table_out), '--output', str(audit_out)],
            cwd=self.root, capture_output=True, text=True, encoding='utf-8',
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        audit = read_json(audit_out)
        self.assertTrue(audit['inputs_unchanged'])
        self.assertEqual(audit['source']['sha256'], sha256(log))
        self.assertEqual(audit['table_output']['sha256'], sha256(table_out))
        self.assertEqual(audit['provenance']['request']['sha256'], sha256(req_path))
        _, rows = _read_csv_dicts(table_out)
        self.assertEqual(rows[0], {'source_line': '1', 't': '62.5', 'v': '10'})

        # Output safety prevents overwriting request JSON.
        with patch.object(sys, 'argv', ['extract_log_table.py', '--request', str(req_path),
                                        '--table-output', str(cfg_dir / 't2.csv'), '--output', str(req_path)]):
            with self.assertRaisesRegex(ValueError, 'overwrite'):
                main()

        # Input drift mid-extraction must fail and publish neither CSV nor JSON.
        drift_csv = cfg_dir / 'drift.csv'
        drift_audit = cfg_dir / 'drift.json'
        orig_sha256 = elt_mod.sha256
        calls = {'n': 0}

        def drifted_sha256(path):
            digest = orig_sha256(path)
            if Path(path).resolve() == log:
                calls['n'] += 1
                if calls['n'] >= 2:
                    return '0' * 64
            return digest

        with patch.object(elt_mod, 'sha256', side_effect=drifted_sha256):
            with patch.object(sys, 'argv', ['extract_log_table.py', '--request', str(req_path),
                                            '--table-output', str(drift_csv), '--output', str(drift_audit)]):
                with self.assertRaisesRegex(ValueError, 'changed during extraction'):
                    main()
        self.assertFalse(drift_csv.exists())
        self.assertFalse(drift_audit.exists())

    def test_schema_validation_and_template_rejected_unedited(self):
        template = read_json(ASSETS / 'log_extract_request.template.json')
        with self.assertRaises(ValueError):
            extract_log_table(template, self.root / 'out.csv', base=self.root)

        base_req = {
            'schema_version': 1,
            'source': {'path': 'a.log'},
            'pattern': r'v=(?P<v>\d+)',
            'fields': [{'name': 'v', 'type': 'int'}],
        }
        bad_cases = [
            {**base_req, 'pattern': r'v=(?P<wrong>\d+)'},
            {**base_req, 'pattern': r'(?P<v>[unclosed'},
            {**base_req, 'pattern': []},
            {**base_req, 'pattern': [
                {'rule_id': 'r1', 'pattern': r'(?P<v>\d+)'},
                {'rule_id': 'r1', 'pattern': r'(?P<v>\d+)'},
            ]},
            {**base_req, 'fields': [{'name': 'source_line', 'type': 'int'}], 'pattern': r'(?P<source_line>\d+)'},
            {**base_req, 'pattern': [{'rule_id': 'r1', 'pattern': r'(?P<rule_id>\w+)'}],
             'fields': [{'name': 'rule_id', 'type': 'str'}]},
            {**base_req, 'fields': [{'name': 'v', 'type': 'timestamp'}]},
            {**base_req, 'unmatched_policy': 'ignore'},
            {**base_req, 'source': {'path': 'a.log', 'encoding': 'no_such_codec_xyz'}},
            {**base_req, 'source': {'path': 'a.log', 'max_lines': 0}},
            {**base_req, 'source': {'path': 'a.log', 'max_lines': True}},
        ]
        for bad in bad_cases:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                extract_log_table(bad, self.root / 'out.csv', base=self.root)


if __name__ == '__main__':
    unittest.main()
