"""Preflight distinguishes dependencies for individual workflows."""
import contextlib
import importlib.metadata
import io
import json
import sys
import unittest
from unittest.mock import patch

from check_environment import main


class EnvironmentPreflightTests(unittest.TestCase):
    def run_preflight(self, args, distributions, modules, browser):
        def version(name):
            if name not in distributions:
                raise importlib.metadata.PackageNotFoundError(name)
            return distributions[name]

        output = io.StringIO()
        with patch('importlib.metadata.version', side_effect=version), \
                patch('importlib.util.find_spec', side_effect=lambda name: object() if name in modules else None), \
                patch('check_environment.find_browser', return_value=browser) as find_browser, \
                contextlib.redirect_stdout(output):
            status = main(args)
        return status, json.loads(output.getvalue()), find_browser

    def test_only_requested_missing_capabilities_affect_exit_status(self):
        versions = {'numpy': '1.26.4'}
        status, report, _ = self.run_preflight([], versions, {'numpy'}, None)
        self.assertEqual(status, 0)
        self.assertEqual(report['prefix'], sys.prefix)
        self.assertEqual(report['packages']['numpy'], '1.26.4')
        self.assertEqual(report['capabilities']['statistics']['status'], 'available')
        self.assertEqual(report['capabilities']['workbook']['status'], 'unavailable')
        self.assertEqual(report['requested_capabilities'], [])
        self.assertEqual(report['missing_capabilities'], [])

        args = ['--expected-prefix', sys.prefix, '--require', 'statistics', '--require', 'workbook']
        status, report, _ = self.run_preflight(args, versions, {'numpy'}, None)
        self.assertEqual(status, 1)
        self.assertEqual(report['requested_capabilities'], ['statistics', 'workbook'])
        self.assertEqual(report['missing_capabilities'], ['workbook'])

    def test_html_and_snapshot_need_only_the_supported_python_version(self):
        args = ['--require', 'html', '--require', 'snapshot']
        for version, expected in [((3, 9), 0), ((3, 8), 1)]:
            with self.subTest(version=version), patch('check_environment.sys.version_info', version):
                status, report, _ = self.run_preflight(args, {}, set(), None)
                self.assertEqual(status, expected)
                self.assertEqual(report['python_minimum'], '3.9')
                self.assertEqual(report['python_supported'], expected == 0)
                self.assertEqual(report['missing_capabilities'], [] if expected == 0 else ['html', 'snapshot'])
                self.assertEqual(report['capabilities']['snapshot']['dependencies'], {})

    def test_browser_preflight_requires_the_transport_and_detects_executable_only(self):
        args = ['--require', 'pdf', '--browser', 'fixture-chromium']
        status, report, finder = self.run_preflight(args, {'websocket-client': '1.8.0'}, {'websocket'}, 'browser.exe')
        self.assertEqual(status, 0)
        finder.assert_called_once_with('fixture-chromium')
        self.assertEqual(report['capabilities']['pdf']['status'], 'available')
        self.assertEqual(report['capabilities']['pdf']['executable'], 'browser.exe')
        self.assertEqual(report['capabilities']['pdf']['launch_status'], 'not_checked')

        for versions, modules, browser in [({}, {'websocket'}, 'browser.exe'),
                                           ({'websocket-client': '1.8.0'}, set(), 'browser.exe'),
                                           ({'websocket-client': '1.8.0'}, {'websocket'}, None)]:
            with self.subTest(versions=versions, modules=modules, browser=browser):
                status, report, _ = self.run_preflight(args, versions, modules, browser)
                self.assertEqual(status, 1)
                self.assertEqual(report['missing_capabilities'], ['pdf'])

    def test_expected_prefix_mismatch_remains_argument_error(self):
        output = io.StringIO()
        with contextlib.redirect_stderr(output), self.assertRaises(SystemExit) as error:
            main(['--expected-prefix', sys.prefix + '-wrong'])
        self.assertEqual(error.exception.code, 2)
        self.assertIn('Wrong interpreter prefix:', output.getvalue())


if __name__ == '__main__':
    unittest.main()
