"""Tiered test runner executing unittest suites in a clean temporary working directory."""
import argparse
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from common import canonical_path  # noqa: E402


SLOW_TESTS = {
    'test_report_snapshot.py',
    'test_plot_results.py',
    'test_report_design.py',
    'test_reader_edition.py',
    'test_skill_workflows.py',
    'test_audit_status.py',
}


def discover_tests(suite, tools_dir=None):
    root = canonical_path(tools_dir or TOOLS_DIR)
    discovered = sorted(p.name for p in root.glob('test_*.py') if p.is_file())
    if suite == 'fast':
        return [name for name in discovered if name not in SLOW_TESTS]
    if suite == 'slow':
        return [name for name in discovered if name in SLOW_TESTS]
    if suite == 'all':
        return discovered
    raise ValueError('Unknown suite: ' + str(suite))


def run_suite(suite='all', *, verbose=False, tools_dir=None):
    root = canonical_path(tools_dir or TOOLS_DIR)
    selected = discover_tests(suite, root)
    if not selected:
        print(f'No tests matched suite={suite!r} under {root}', file=sys.stderr)
        return 1

    env = os.environ.copy()
    existing_pythonpath = env.get('PYTHONPATH')
    env['PYTHONPATH'] = (
        f'{root}{os.pathsep}{existing_pythonpath}' if existing_pythonpath else str(root)
    )
    env['PYTHONUTF8'] = '1'

    results = []
    total_start = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix='awc_tests_') as tmp:
        work_dir = canonical_path(tmp)
        print(f'Suite: {suite} ({len(selected)} test files) | cwd: {work_dir}')
        print('-' * 72)
        for filename in selected:
            module = Path(filename).stem
            cmd = [sys.executable, '-B', '-X', 'utf8', '-m', 'unittest']
            if verbose:
                cmd.append('-v')
            cmd.append(module)
            started = time.perf_counter()
            proc = subprocess.run(
                cmd,
                cwd=str(work_dir),
                env=env,
                capture_output=True,
                text=True,
                encoding='utf-8',
                errors='replace',
            )
            elapsed = time.perf_counter() - started
            passed = proc.returncode == 0
            status = 'PASS' if passed else 'FAIL'
            results.append((filename, passed, elapsed))
            print(f'{status:4s}  {elapsed:6.2f}s  {filename}', flush=True)
            if verbose or not passed:
                output = ''.join(part for part in (proc.stdout, proc.stderr) if part)
                if output.strip():
                    for line in output.rstrip().splitlines():
                        print(f'    {line}')

    total_elapsed = time.perf_counter() - total_start
    passed_count = sum(1 for _, ok, _ in results if ok)
    failed_count = len(results) - passed_count
    print('-' * 72)
    print(f'Total: {passed_count} passed, {failed_count} failed in {total_elapsed:.2f}s')
    return 0 if failed_count == 0 else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--suite',
        choices=['fast', 'slow', 'all'],
        default='all',
        help='Select fast, slow, or all discovered test_*.py modules',
    )
    parser.add_argument('-v', '--verbose', action='store_true', help='Print per-test unittest output')
    args = parser.parse_args(argv)
    return run_suite(args.suite, verbose=args.verbose)


if __name__ == '__main__':
    raise SystemExit(main())
