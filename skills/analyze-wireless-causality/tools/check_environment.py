"""Inspect the invoked environment without installing or switching packages."""
import argparse
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import sys

from check_report_layout import find_browser


DEPENDENCIES = {
    'html': (),
    'snapshot': (),
    'images': ('Pillow',),
    'workbook': ('openpyxl',),
    'parquet': ('pyarrow',),
    'statistics': ('numpy',),
    'plots': ('numpy', 'matplotlib'),
    'tigramite': ('tigramite',),
    'browser': ('websocket-client',),
    'pdf': ('websocket-client',),
}
MODULE_MAP = {'websocket-client': 'websocket', 'Pillow': 'PIL'}
BROWSER_CAPABILITIES = {'browser', 'pdf'}
MINIMUM_PYTHON = (3, 9)


def module_is_discoverable(name):
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def inspect_environment(browser):
    python_supported = sys.version_info[:2] >= MINIMUM_PYTHON
    packages = {}
    for name in ('numpy', 'pandas', 'scipy', 'openpyxl', 'matplotlib', 'Pillow', 'pyarrow', 'tigramite', 'websocket-client'):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None

    dependencies = {}
    for name in dict.fromkeys(name for group in DEPENDENCIES.values() for name in group):
        module = MODULE_MAP.get(name, name)
        discovered = module_is_discoverable(module)
        dependencies[name] = {'module': module, 'module_discoverable': discovered, 'version': packages[name],
                              'available': discovered and (name != 'websocket-client' or packages[name] is not None)}

    executable = None
    browser_reason = None
    try:
        executable = find_browser(browser)
    except (ValueError, OSError) as exc:
        browser_reason = str(exc)
    if executable is None and browser_reason is None:
        browser_reason = 'No existing Chromium executable found'

    capabilities = {}
    for capability, names in DEPENDENCIES.items():
        missing = [name for name in names if not dependencies[name]['available']]
        browser_needed = capability in BROWSER_CAPABILITIES
        entry = {'dependencies': {name: dependencies[name] for name in names}, 'missing_dependencies': missing,
                 'status': 'available' if python_supported and not missing and (executable or not browser_needed)
                 else 'unavailable',
                 'scope': 'Package discovery only. Imports and workflow execution were not tested.'}
        if browser_needed:
            entry.update(executable=executable, launch_status='not_checked',
                         scope='Package and browser executable discovery only. Browser launch and rendering were not tested.')
            if browser_reason is not None:
                entry['browser_reason'] = browser_reason
        elif capability == 'tigramite':
            entry['scope'] = 'Optional package discovery only. The selected external adapter and test were not checked.'
        elif not names:
            entry['scope'] = ('Standard library core. Verifying XLSX evidence requires workbook support; '
                              'verifying raster PNG/JPEG/WebP figures requires images (Pillow) support. '
                              'The specific ledger and workflow were not checked.')
        capabilities[capability] = entry
    return {'executable': sys.executable, 'prefix': sys.prefix, 'python': sys.version,
            'python_minimum': '.'.join(str(part) for part in MINIMUM_PYTHON), 'python_supported': python_supported,
            'conda_environment': os.environ.get('CONDA_DEFAULT_ENV'), 'packages': packages,
            'capabilities': capabilities}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expected-prefix')
    parser.add_argument('--require', action='append', choices=DEPENDENCIES, default=[],
                        help='Require discoverable prerequisites for a specific capability. Repeat as needed.')
    parser.add_argument('--browser', help='Existing Chrome/Edge/Chromium executable to detect without launching')
    args = parser.parse_args(argv)
    if args.expected_prefix and Path(args.expected_prefix).resolve() != Path(sys.prefix).resolve():
        parser.error('Wrong interpreter prefix: ' + sys.prefix)

    report = inspect_environment(args.browser)
    requested = list(dict.fromkeys(args.require))
    missing = [name for name in requested if report['capabilities'][name]['status'] != 'available']
    report.update(requested_capabilities=requested, missing_capabilities=missing)
    print(json.dumps(report, indent=2))
    return 1 if missing else 0


if __name__ == '__main__':
    raise SystemExit(main())
