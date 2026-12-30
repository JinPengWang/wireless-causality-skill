"""Unified CLI facade for the analyze-wireless-causality skill.

Provides five workflow subcommands built on top of the skill's existing
validation, environment, layout, and reader-edition modules:
  - doctor: inspect Python/package/browser prerequisites and source-tree hygiene
  - init-run: create a fresh external run workspace and populated run manifest
  - lock-hashes: verify, fill, or explicitly update SHA256 descriptors in JSON files
  - draft-ledger: scaffold a schema v3 evidence ledger from a run workspace
  - verify-all: aggregate ledger, numerical, layout, and reader-edition checks
"""
import argparse
import copy
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

_TOOLS_DIR = Path(__file__).resolve().parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

import check_environment
import check_reader_edition
import check_report_layout
import evidence_model
from common import atomic_text, canonical_path, ensure_output_safe, read_json, sha256, write_json
from report_labels import EN as EN_LABELS, ZH as ZH_LABELS


SKILL_ROOT = _TOOLS_DIR.parent
VALID_TASKS = ('explore', 'compare', 'diagnose', 'effect', 'field_check')
VALID_PROTOCOLS = ('generic', 'sle', 'wifi')
VALID_LANGUAGES = ('zh-CN', 'en')
VALID_FORMATS = ('markdown', 'html', 'json', 'pdf')
PLACEHOLDER_PREFIXES = ('REPLACE_', 'TODO', 'TBD')
ARTIFACT_EXTENSIONS = {'.json', '.csv', '.xlsx'}
CONFIG_NAME_MARKERS = ('request', 'manifest', 'presentation')
TOP_LEVEL_LEFTOVERS = {'logs', 'results', '__pycache__'}
TOOLS_LEFTOVERS = {'runs', '__pycache__'}


def _norm_key(path):
    return os.path.normcase(str(path))


def _is_same_or_within(candidate, root):
    for follow in (True, False):
        cand = canonical_path(candidate, follow_symlinks=follow)
        base = canonical_path(root, follow_symlinks=follow)
        cand_key = _norm_key(cand)
        base_key = _norm_key(base)
        if cand_key == base_key:
            return True
        if any(_norm_key(parent) == base_key for parent in cand.parents):
            return True
    return False


def _read_version_file(skill_root):
    version_path = Path(skill_root) / 'VERSION'
    try:
        if not version_path.is_file():
            return None
        text = version_path.read_text(encoding='utf-8-sig').strip()
        return text or None
    except OSError:
        return None


def _resolve_skill_revision(skill_root):
    version = _read_version_file(skill_root)
    commit = None
    try:
        completed = subprocess.run(
            ['git', 'rev-parse', '--short', 'HEAD'],
            cwd=str(skill_root),
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if completed.returncode == 0:
            candidate = completed.stdout.strip()
            if candidate:
                commit = candidate
    except (OSError, subprocess.SubprocessError):
        commit = None
    if version and commit:
        return f'{version}+{commit}'
    if version:
        return version
    if commit:
        return commit
    return 'local-tree'


def _describe_leftover(entry):
    try:
        if entry.is_dir():
            try:
                count = sum(1 for _ in entry.iterdir())
                return f'Unexpected runtime directory ({count} entries)'
            except (PermissionError, OSError) as exc:
                return f'Unexpected runtime directory (contents unreadable: {type(exc).__name__})'
        return 'Unexpected runtime file'
    except (PermissionError, OSError) as exc:
        return f'Unexpected runtime leftover (metadata unreadable: {type(exc).__name__})'


def inspect_source_tree_hygiene(skill_root=None):
    """Scan skill_root top-level and tools/ for runtime leftovers without failing on ACL errors."""
    root = canonical_path(SKILL_ROOT if skill_root is None else skill_root)
    findings = []
    try:
        top_entries = sorted(root.iterdir(), key=lambda p: p.name.lower())
    except (PermissionError, OSError) as exc:
        findings.append({
            'path': '.',
            'kind': 'access_error',
            'detail': f'Could not list skill_root: {type(exc).__name__}: {exc}',
        })
        top_entries = []

    for entry in top_entries:
        if entry.name.lower() in TOP_LEVEL_LEFTOVERS:
            findings.append({
                'path': entry.name,
                'kind': 'runtime_leftover',
                'detail': _describe_leftover(entry),
            })

    tools_dir = root / 'tools'
    try:
        tools_is_dir = tools_dir.is_dir()
    except (PermissionError, OSError) as exc:
        findings.append({
            'path': 'tools',
            'kind': 'access_error',
            'detail': f'Could not inspect tools directory: {type(exc).__name__}: {exc}',
        })
        tools_is_dir = False

    if tools_is_dir:
        try:
            tool_entries = sorted(tools_dir.iterdir(), key=lambda p: p.name.lower())
        except (PermissionError, OSError) as exc:
            findings.append({
                'path': 'tools',
                'kind': 'access_error',
                'detail': f'Could not list tools directory: {type(exc).__name__}: {exc}',
            })
            tool_entries = []
        for entry in tool_entries:
            if entry.name.lower() in TOOLS_LEFTOVERS:
                findings.append({
                    'path': f'tools/{entry.name}',
                    'kind': 'runtime_leftover',
                    'detail': _describe_leftover(entry),
                })

    return {
        'status': 'warning' if findings else 'clean',
        'findings': findings,
    }


def doctor(browser=None, require=(), output=None, *, skill_root=None):
    """Run environment preflight, source-tree hygiene check, and VERSION discovery."""
    root = canonical_path(SKILL_ROOT if skill_root is None else skill_root)
    report = dict(check_environment.inspect_environment(browser))
    requested = list(dict.fromkeys(require))
    unknown = [cap for cap in requested if cap not in check_environment.DEPENDENCIES]
    if unknown:
        raise ValueError('Unknown required capabilities: ' + ', '.join(unknown))
    missing = [cap for cap in requested if report['capabilities'][cap]['status'] != 'available']
    report['skill_root'] = str(root)
    report['skill_version'] = _read_version_file(root)
    report['source_tree_hygiene'] = inspect_source_tree_hygiene(root)
    report['requested_capabilities'] = requested
    report['missing_capabilities'] = missing
    if output is not None:
        write_json(output, report)
    exit_code = 1 if missing else 0
    return report, exit_code


def _parse_formats(raw_formats):
    if isinstance(raw_formats, (list, tuple)):
        parts = [str(item).strip().lower() for item in raw_formats]
    elif isinstance(raw_formats, str):
        parts = [part.strip().lower() for part in raw_formats.split(',')]
    else:
        raise ValueError('formats must be a comma-separated string or list')
    if not parts or any(not part for part in parts):
        raise ValueError('formats must be a nonempty comma-separated list of report formats')
    unknown = [part for part in parts if part not in VALID_FORMATS]
    if unknown:
        raise ValueError('Unsupported report formats: ' + ', '.join(sorted(set(unknown)))
                         + f' (supported: {", ".join(VALID_FORMATS)})')
    return list(dict.fromkeys(parts))


def init_run(
    run_dir,
    question,
    *,
    task='explore',
    protocol='generic',
    language='en',
    formats='markdown,html,json',
    input_root=None,
    skill_root=None,
):
    """Initialize a fresh run workspace outside skill_root with logs/run_manifest.json."""
    if not isinstance(question, str) or not question.strip():
        raise ValueError('question must be a nonempty string')
    if task not in VALID_TASKS:
        raise ValueError(f'Unsupported task {task!r}; expected one of {", ".join(VALID_TASKS)}')
    if protocol not in VALID_PROTOCOLS:
        raise ValueError(f'Unsupported protocol {protocol!r}; expected one of {", ".join(VALID_PROTOCOLS)}')
    if language not in VALID_LANGUAGES:
        raise ValueError(f'Unsupported language {language!r}; expected one of {", ".join(VALID_LANGUAGES)}')
    parsed_formats = _parse_formats(formats)

    root = canonical_path(SKILL_ROOT if skill_root is None else skill_root)
    if _is_same_or_within(run_dir, root):
        raise ValueError('Run directory must be outside skill_root: ' + str(canonical_path(run_dir)))

    run_root = canonical_path(run_dir)
    if run_root.exists():
        if not run_root.is_dir():
            raise ValueError('Run directory path already exists and is not a directory: ' + str(run_root))
        if next(run_root.iterdir(), None) is not None:
            raise ValueError('Run directory already exists and is non-empty: ' + str(run_root))

    resolved_input_root = None
    if input_root is not None:
        if not isinstance(input_root, str) or not input_root.strip():
            raise ValueError('input_root must be a nonempty path when supplied')
        candidate_input = canonical_path(input_root)
        if candidate_input.exists() and not candidate_input.is_dir():
            raise ValueError('input_root must be a directory: ' + str(candidate_input))
        resolved_input_root = str(candidate_input)

    template_path = root / 'assets' / 'run_manifest.template.json'
    manifest = read_json(template_path)
    manifest['question'] = question.strip()
    manifest['task'] = task
    manifest['report_language'] = language
    manifest['report_formats'] = parsed_formats
    manifest['input_root'] = resolved_input_root
    runtime = manifest.get('runtime')
    if not isinstance(runtime, dict):
        runtime = {}
        manifest['runtime'] = runtime
    runtime['conda_name'] = os.environ.get('CONDA_DEFAULT_ENV')
    runtime['conda_prefix'] = os.environ.get('CONDA_PREFIX')
    runtime['resolved_executable'] = str(canonical_path(sys.executable))
    manifest['skill_root'] = str(root)
    manifest['protocol'] = protocol

    run_root.mkdir(parents=True, exist_ok=True)
    directories = {}
    for name in ('tools', 'logs', 'results'):
        subdir = run_root / name
        subdir.mkdir(parents=True, exist_ok=True)
        directories[name] = str(subdir)

    manifest_path = run_root / 'logs' / 'run_manifest.json'
    write_json(manifest_path, manifest, inputs=[template_path])
    return {
        'run_root': str(run_root),
        'manifest': str(manifest_path),
        'directories': directories,
    }


def _escape_pointer_token(token):
    return str(token).replace('~', '~0').replace('/', '~1')


def _is_placeholder_hash(value):
    if value is None:
        return True
    if not isinstance(value, str):
        return False
    stripped = value.strip()
    return not stripped or stripped.startswith(PLACEHOLDER_PREFIXES)


def lock_hashes(file_path, *, in_place=False, output=None, update=False, base=None):
    """Inspect and lock SHA256 descriptors in a JSON file."""
    if in_place and output is not None:
        raise ValueError('Specify either --in-place or --output, not both')
    target_json = canonical_path(file_path)
    if not target_json.is_file():
        raise ValueError('Target JSON file does not exist: ' + str(target_json))
    data = read_json(target_json)

    explicit_base = canonical_path(base) if base is not None else None
    if explicit_base is not None:
        default_base = explicit_base
    elif isinstance(data, dict) and data.get('path_base') == 'cwd':
        default_base = canonical_path(Path.cwd())
    else:
        default_base = target_json.parent

    entries = []
    counts = {'filled': 0, 'verified': 0, 'updated': 0}
    resolved_targets = []

    def resolve_entry_path(raw_path, current_base, is_profile_ref):
        if not raw_path.strip():
            raise ValueError('Artifact path must be a nonempty string')
        candidate_raw = Path(raw_path)
        if candidate_raw.is_absolute():
            return canonical_path(candidate_raw)
        primary = canonical_path(current_base / candidate_raw)
        if primary.is_file():
            return primary
        if is_profile_ref:
            for fallback_base in (default_base, target_json.parent):
                fallback = canonical_path(fallback_base / candidate_raw)
                if fallback.is_file():
                    return fallback
        return primary

    def walk(node, current_base, pointer, is_profile_ref=False):
        if isinstance(node, list):
            for idx, item in enumerate(node):
                walk(item, current_base, f'{pointer}/{idx}', is_profile_ref=is_profile_ref)
            return
        if not isinstance(node, dict):
            return

        resolved_self = None
        if (
            'path' in node
            and 'sha256' in node
            and isinstance(node['path'], str)
            and (node['sha256'] is None or isinstance(node['sha256'], str))
        ):
            raw_path = node['path']
            if not raw_path.strip():
                raise ValueError(f'Empty path at {pointer or "/"}')
            resolved_self = resolve_entry_path(raw_path, current_base, is_profile_ref)
            if not resolved_self.is_file():
                raise ValueError(
                    f'Referenced file not found at {pointer or "/"}: {raw_path} '
                    f'(resolved: {resolved_self})'
                )
            actual = sha256(resolved_self)
            resolved_targets.append(resolved_self)
            existing = node['sha256']
            if _is_placeholder_hash(existing):
                node['sha256'] = actual
                action = 'filled'
                counts['filled'] += 1
            elif existing == actual:
                action = 'verified'
                counts['verified'] += 1
            elif update:
                node['sha256'] = actual
                action = 'updated'
                counts['updated'] += 1
            else:
                raise ValueError(
                    f'SHA256 mismatch at {pointer or "/"} ({raw_path}): '
                    f'declared {existing!r}, actual {actual!r}. Pass --update to replace.'
                )
            record = {
                'pointer': pointer or '/',
                'path': raw_path,
                'resolved_path': str(resolved_self),
                'sha256': actual,
                'action': action,
            }
            if action == 'updated':
                record['previous_sha256'] = existing
            entries.append(record)
        elif isinstance(node.get('path'), str) and node['path'].strip():
            candidate = resolve_entry_path(node['path'], current_base, is_profile_ref)
            if candidate.is_file():
                resolved_self = candidate

        for key, value in node.items():
            child_pointer = f'{pointer}/{_escape_pointer_token(key)}'
            if key in {'reference_artifacts', 'references'} and resolved_self is not None:
                walk(value, resolved_self.parent, child_pointer, is_profile_ref=True)
            else:
                walk(value, current_base, child_pointer, is_profile_ref=is_profile_ref)

    walk(data, default_base, '', is_profile_ref=False)

    written = None
    if in_place:
        text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
        atomic_text(target_json, text)
        written = str(target_json)
    elif output is not None:
        out_path = canonical_path(output)
        write_json(out_path, data, inputs=[target_json, *resolved_targets])
        written = str(out_path)

    return {
        'file': str(target_json),
        'filled': counts['filled'],
        'verified': counts['verified'],
        'updated': counts['updated'],
        'entries': entries,
        'written': written,
    }


def _relative_artifact_path(artifact_path, base_dir):
    try:
        rel = os.path.relpath(str(artifact_path), str(base_dir))
        return Path(rel).as_posix()
    except ValueError:
        return str(artifact_path)


def _infer_artifact_role(path):
    name = path.name.lower()
    if path.suffix.lower() == '.json' and any(marker in name for marker in CONFIG_NAME_MARKERS):
        return 'configuration'
    return 'source'


def _discover_run_artifacts(run_root, output_path):
    discovered = []
    seen = set()
    output_resolved = canonical_path(output_path)
    for sub in ('logs', 'results'):
        directory = run_root / sub
        if not directory.is_dir():
            continue
        candidates = sorted(
            (p for p in directory.rglob('*') if p.is_file() and p.suffix.lower() in ARTIFACT_EXTENSIONS),
            key=lambda p: _norm_key(canonical_path(p)),
        )
        for path in candidates:
            resolved = canonical_path(path)
            key = _norm_key(resolved)
            if key in seen:
                continue
            seen.add(key)
            if _norm_key(resolved) == _norm_key(output_resolved):
                continue
            if output_resolved.exists() and os.path.samefile(resolved, output_resolved):
                continue
            discovered.append(resolved)
    return discovered


def draft_ledger(
    run_dir,
    output,
    *,
    title=None,
    question=None,
    language=None,
    skill_root=None,
):
    """Draft a schema v3 evidence ledger with real provenance and untouched reasoning placeholders."""
    run_root = canonical_path(run_dir)
    if not run_root.is_dir():
        raise ValueError('Run directory does not exist or is not a directory: ' + str(run_root))
    if title is not None and (not isinstance(title, str) or not title.strip()):
        raise ValueError('title must be a nonempty string when supplied')
    if question is not None and (not isinstance(question, str) or not question.strip()):
        raise ValueError('question must be a nonempty string when supplied')
    if language is not None and language not in VALID_LANGUAGES:
        raise ValueError(f'Unsupported language {language!r}; expected one of {", ".join(VALID_LANGUAGES)}')

    root = canonical_path(SKILL_ROOT if skill_root is None else skill_root)
    template_path = root / 'assets' / 'evidence_ledger.template.json'
    ledger = copy.deepcopy(read_json(template_path))

    manifest_path = run_root / 'logs' / 'run_manifest.json'
    manifest = None
    if manifest_path.is_file():
        manifest = read_json(manifest_path)

    output_path = canonical_path(output)
    protected_inputs = [template_path]
    if manifest_path.is_file():
        protected_inputs.append(manifest_path)
    if isinstance(manifest, dict):
        for src in manifest.get('sources', []):
            if isinstance(src, str) and src.strip():
                protected_inputs.append(canonical_path(src))
            elif isinstance(src, dict) and isinstance(src.get('path'), str) and src['path'].strip():
                protected_inputs.append(canonical_path(src['path']))

    # Protect all existing candidate input files under run_dir/logs and run_dir/results
    # so draft-ledger never overwrites an existing input or prior evidence file.
    for sub in ('logs', 'results'):
        directory = run_root / sub
        if directory.is_dir():
            for existing in directory.rglob('*'):
                if existing.is_file() and existing.suffix.lower() in ARTIFACT_EXTENSIONS:
                    protected_inputs.append(canonical_path(existing))

    # Fail fast before hashing if output path collides with any protected input.
    ensure_output_safe(output_path, protected_inputs, '.json')

    resolved_language = language
    if resolved_language is None and isinstance(manifest, dict):
        manifest_lang = manifest.get('report_language')
        if isinstance(manifest_lang, str) and manifest_lang.strip():
            resolved_language = manifest_lang.strip()
    if resolved_language is None:
        resolved_language = 'en'

    resolved_question = question.strip() if question is not None else None
    if resolved_question is None and isinstance(manifest, dict):
        manifest_q = manifest.get('question')
        if isinstance(manifest_q, str) and manifest_q.strip():
            resolved_question = manifest_q.strip()

    if title is not None:
        resolved_title = title.strip()
    else:
        resolved_title = ZH_LABELS['title'] if resolved_language == 'zh-CN' else EN_LABELS['title']

    ledger['language'] = resolved_language
    ledger['title'] = resolved_title
    if resolved_question is not None:
        ledger['question'] = resolved_question

    env_info = check_environment.inspect_environment(None)
    skill_revision = _resolve_skill_revision(root)
    ledger['provenance']['skill_revision'] = skill_revision
    ledger['provenance']['runtime'] = {
        'executable': env_info['executable'],
        'python': env_info['python'],
        'packages': env_info['packages'],
    }

    discovered = _discover_run_artifacts(run_root, output_path)
    artifacts = []
    for path in discovered:
        artifacts.append({
            'role': _infer_artifact_role(path),
            'path': _relative_artifact_path(path, output_path.parent),
            'sha256': sha256(path),
        })
    artifacts.sort(key=lambda item: (item['role'], item['path']))
    ledger['provenance']['artifacts'] = artifacts

    write_json(output_path, ledger, inputs=protected_inputs)
    return {
        'output': str(output_path),
        'run_root': str(run_root),
        'language': ledger['language'],
        'title': ledger['title'],
        'question': ledger['question'],
        'skill_revision': skill_revision,
        'artifacts_count': len(artifacts),
        'manifest_loaded': manifest is not None,
    }


def _summarize_numerical_checks(numeric):
    if not isinstance(numeric, dict):
        return {'status': 'not_checked', 'reason': 'No numerical check results available'}
    if 'status' in numeric and 'claims' not in numeric:
        return dict(numeric)
    claims = numeric.get('claims', [])
    artifacts = numeric.get('artifacts', {})
    failed_claims = sum(1 for c in claims if c.get('status') in {'failed', 'mismatch'})
    passed_claims = sum(1 for c in claims if c.get('status') == 'passed')
    not_checked_claims = sum(1 for c in claims if c.get('status') == 'not_checked')
    failed_artifacts = sum(1 for a in artifacts.values() if a.get('integrity') == 'failed')
    if failed_claims or failed_artifacts:
        status = 'failed'
    elif not_checked_claims:
        status = 'partial'
    elif not claims:
        status = 'not_applicable'
    else:
        status = 'passed'
    return {
        'status': status,
        'claim_count': len(claims),
        'passed_count': passed_claims,
        'failed_count': failed_claims,
        'not_checked_count': not_checked_claims,
        'failed_artifacts': failed_artifacts,
        'all_arithmetic_checked': bool(numeric.get('all_arithmetic_checked', False)),
    }


def _make_artifact_descriptor(path):
    resolved = canonical_path(path)
    if not resolved.is_file():
        raise ValueError('Artifact does not exist or is not a file: ' + str(resolved))
    return {'path': str(resolved), 'sha256': sha256(resolved)}


def verify_all(
    ledger,
    *,
    presentation=None,
    html=None,
    audit=None,
    theme=None,
    static_only=False,
    browser=None,
    output=None,
):
    """Run ledger, numerical, optional layout, and optional reader-edition verification."""
    ledger_path = canonical_path(ledger)
    protected = [ledger_path]
    for optional_path in (presentation, html, audit, theme):
        if optional_path is not None:
            protected.append(canonical_path(optional_path))
    if output is not None:
        ensure_output_safe(output, protected, '.json')

    report = None
    numeric_raw = None
    try:
        report = read_json(ledger_path)
        if isinstance(report, dict):
            protected.extend(evidence_model.protected_artifacts(report, ledger_path.parent, ledger_path))
        numeric_raw = {}
        evidence_model.validate_evidence(report, ledger_path.parent, _numerical_results=numeric_raw)
        ledger_summary = {
            'status': 'passed',
            'path': str(ledger_path),
            'schema_version': report.get('schema_version'),
            'analysis_status': report.get('analysis_status'),
        }
    except (ValueError, KeyError, TypeError, OSError, ImportError) as exc:
        ledger_summary = {
            'status': 'failed',
            'path': str(ledger_path),
            'error': f'{type(exc).__name__}: {exc}',
        }
        if isinstance(report, dict) and report.get('schema_version') == 3 and isinstance(report.get('numeric_claims'), dict):
            try:
                numeric_raw = evidence_model.numerical_checks(report, ledger_path.parent)
            except (ValueError, KeyError, TypeError, OSError) as num_exc:
                numeric_raw = {'status': 'failed', 'reason': f'{type(num_exc).__name__}: {num_exc}'}
        else:
            numeric_raw = {'status': 'not_checked', 'reason': 'Ledger validation failed'}

    numerical_summary = _summarize_numerical_checks(numeric_raw)

    layout_raw = None
    if html is not None:
        html_path = canonical_path(html)
        try:
            if not html_path.is_file():
                raise ValueError('HTML report does not exist: ' + str(html_path))
            companions = []
            if audit is not None:
                audit_candidate = canonical_path(audit)
                if audit_candidate.is_file():
                    companions.append(audit_candidate)
            with tempfile.TemporaryDirectory(prefix='awc_layout_') as tmpdir:
                tmp_out = Path(tmpdir) / 'layout_check.json'
                layout_raw = check_report_layout.check(
                    html_path,
                    tmp_out,
                    browser=browser,
                    use_browser=not static_only,
                    companions=companions,
                )
            layout_summary = {
                'status': layout_raw['automatic_status'],
                'html': layout_raw['html'],
                'static_status': layout_raw['static']['status'],
                'static_errors': layout_raw['static']['errors'],
                'static_warnings': layout_raw['static']['warnings'],
                'browser_status': layout_raw['browser']['status'],
                'browser_reason': layout_raw['browser'].get('reason'),
                'input_integrity': layout_raw['input_integrity']['status'],
            }
        except (ValueError, KeyError, TypeError, OSError) as exc:
            layout_summary = {
                'status': 'failed',
                'html': str(html_path),
                'error': f'{type(exc).__name__}: {exc}',
            }
    else:
        layout_summary = {'status': 'not_requested'}

    reader_raw = None
    if presentation is not None and html is not None and audit is not None:
        try:
            request = {
                'schema_version': 1,
                'ledger': _make_artifact_descriptor(ledger_path),
                'presentation': _make_artifact_descriptor(presentation),
                'reader': _make_artifact_descriptor(html),
                'audit': _make_artifact_descriptor(audit),
                'renderer': {'kind': 'standard'},
            }
            if theme is not None:
                request['theme'] = _make_artifact_descriptor(theme)
            reader_raw = check_reader_edition.check(request, ledger_path.parent)
            checks_list = reader_raw.get('checks', [])
            failed_checks = [c['id'] for c in checks_list if c.get('status') == 'failed']
            passed_checks = [c['id'] for c in checks_list if c.get('status') == 'passed']
            reader_summary = {
                'status': reader_raw['status'],
                'reader': reader_raw['reader'],
                'total_checks': len(checks_list),
                'passed_checks': len(passed_checks),
                'failed_checks': failed_checks,
                'portability': reader_raw.get('portability', {}).get('status'),
            }
        except (ValueError, KeyError, TypeError, OSError, ImportError) as exc:
            reader_summary = {
                'status': 'failed',
                'error': f'{type(exc).__name__}: {exc}',
            }
    elif presentation is not None or audit is not None:
        missing_flags = [
            flag for flag, val in (('--presentation', presentation), ('--html', html), ('--audit', audit))
            if val is None
        ]
        reader_summary = {
            'status': 'not_checked',
            'reason': 'Reader-edition check requires all of --presentation, --html, and --audit; missing: '
                      + ', '.join(missing_flags),
        }
    else:
        reader_summary = {'status': 'not_requested'}

    component_statuses = [
        ledger_summary['status'],
        numerical_summary['status'],
        layout_summary['status'],
        reader_summary['status'],
    ]
    if any(status == 'failed' for status in component_statuses):
        overall_status = 'failed'
        exit_code = 1
    elif any(status in {'partial', 'not_checked'} for status in component_statuses):
        overall_status = 'partial'
        exit_code = 2
    else:
        overall_status = 'passed'
        exit_code = 0

    concise = {
        'overall_status': overall_status,
        'ledger': ledger_summary,
        'numerical_checks': numerical_summary,
        'layout': layout_summary,
        'reader_edition': reader_summary,
    }
    full_report = {
        'schema_version': 1,
        'overall_status': overall_status,
        'ledger': ledger_summary,
        'numerical_checks': {**numerical_summary, 'details': numeric_raw},
        'layout': {**layout_summary, 'details': layout_raw} if layout_raw is not None else layout_summary,
        'reader_edition': {**reader_summary, 'details': reader_raw} if reader_raw is not None else reader_summary,
    }
    if output is not None:
        out_path = canonical_path(output)
        write_json(out_path, full_report, inputs=protected)
        concise['output'] = str(out_path)
    return concise, exit_code


def build_parser():
    parser = argparse.ArgumentParser(
        prog='awc',
        description='Unified CLI facade for analyze-wireless-causality workflows.',
    )
    subparsers = parser.add_subparsers(dest='command', required=True)

    p_doctor = subparsers.add_parser(
        'doctor',
        help='Inspect interpreter, dependencies, browser discovery, VERSION, and source-tree hygiene.',
    )
    p_doctor.add_argument('--browser', help='Existing Chrome/Edge/Chromium executable to detect without launching.')
    p_doctor.add_argument(
        '--require',
        action='extend',
        nargs='+',
        choices=list(check_environment.DEPENDENCIES),
        default=[],
        help='Require discoverable prerequisites for specific capabilities (repeatable or space-separated).',
    )
    p_doctor.add_argument('--output', help='Optional JSON path to write the full doctor report.')

    p_init = subparsers.add_parser(
        'init-run',
        help='Initialize a fresh external run directory and logs/run_manifest.json.',
    )
    p_init.add_argument('--run-dir', required=True, help='Fresh directory outside skill_root for this run.')
    p_init.add_argument('--question', required=True, help='Investigation question recorded in run_manifest.json.')
    p_init.add_argument('--task', choices=VALID_TASKS, default='explore', help='Investigation task type.')
    p_init.add_argument('--protocol', choices=VALID_PROTOCOLS, default='generic', help='Target wireless protocol.')
    p_init.add_argument('--language', choices=VALID_LANGUAGES, default='en', help='Report language.')
    p_init.add_argument(
        '--formats',
        default='markdown,html,json',
        help='Comma-separated report formats (e.g. markdown,html,json).',
    )
    p_init.add_argument('--input-root', help='Optional authorized raw input root directory.')

    p_lock = subparsers.add_parser(
        'lock-hashes',
        help='Verify, fill placeholders, or explicitly update SHA256 descriptors in a JSON file.',
    )
    p_lock.add_argument('--file', required=True, help='Target JSON file containing path/sha256 descriptors.')
    write_mode = p_lock.add_mutually_exclusive_group()
    write_mode.add_argument('--in-place', action='store_true', help='Atomically overwrite --file with locked hashes.')
    write_mode.add_argument('--output', help='Write updated JSON to a fresh output path.')
    p_lock.add_argument('--update', action='store_true', help='Allow replacing existing mismatched SHA256 values.')
    p_lock.add_argument('--base', help='Explicit base directory for resolving relative artifact paths.')

    p_draft = subparsers.add_parser(
        'draft-ledger',
        help='Create a schema v3 evidence ledger draft with real provenance and untouched reasoning placeholders.',
    )
    p_draft.add_argument('--run-dir', required=True, help='Existing run directory containing logs/ and results/.')
    p_draft.add_argument('--output', required=True, help='Output JSON path for the drafted v3 ledger.')
    p_draft.add_argument('--title', help='Optional report title.')
    p_draft.add_argument('--question', help='Optional investigation question (overrides run_manifest.json).')
    p_draft.add_argument('--language', choices=VALID_LANGUAGES, help='Optional language (overrides run_manifest.json).')

    p_verify = subparsers.add_parser(
        'verify-all',
        help='Run ledger, numerical, optional HTML layout, and optional reader-edition verification.',
    )
    p_verify.add_argument('--ledger', required=True, help='Evidence ledger JSON path.')
    p_verify.add_argument('--presentation', help='Optional presentation JSON path (v2/v3).')
    p_verify.add_argument('--html', help='Optional generated offline HTML report path.')
    p_verify.add_argument('--audit', help='Optional companion .audit.json path.')
    p_verify.add_argument('--theme', help='Optional theme override JSON path.')
    p_verify.add_argument('--browser', help='Optional Chromium executable path for browser layout verification.')
    p_verify.add_argument('--static-only', action='store_true', help='Skip browser execution during HTML layout check.')
    p_verify.add_argument('--output', help='Optional JSON path to write the full verification summary.')

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == 'doctor':
            report, code = doctor(browser=args.browser, require=args.require, output=args.output)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return code
        if args.command == 'init-run':
            summary = init_run(
                args.run_dir,
                args.question,
                task=args.task,
                protocol=args.protocol,
                language=args.language,
                formats=args.formats,
                input_root=args.input_root,
            )
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return 0
        if args.command == 'lock-hashes':
            summary = lock_hashes(
                args.file,
                in_place=args.in_place,
                output=args.output,
                update=args.update,
                base=args.base,
            )
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return 0
        if args.command == 'draft-ledger':
            summary = draft_ledger(
                args.run_dir,
                args.output,
                title=args.title,
                question=args.question,
                language=args.language,
            )
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return 0
        if args.command == 'verify-all':
            summary, code = verify_all(
                args.ledger,
                presentation=args.presentation,
                html=args.html,
                audit=args.audit,
                theme=args.theme,
                static_only=args.static_only,
                browser=args.browser,
                output=args.output,
            )
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return code
    except (ValueError, OSError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
