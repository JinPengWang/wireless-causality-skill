"""Archive a validated report ledger, exact evidence bytes and offline renderer.

This is a file-only operation. Historical source code is copied, never imported
or executed. An explicit historical source root may recover provenance tools
only when every recorded SHA256 still matches; evidence hashes are never reset.
"""
import argparse
import copy
import hashlib
import json
import os
import posixpath
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from common import canonical_path, read_json, sha256
from evidence_model import validate_evidence
from reexport_report import settings_digest


DEFAULT_SKILL = Path(__file__).resolve().parents[1]
# Dependencies of the standard renderer and its packaged environment, layout,
# and reader checks. The reader check uses snapshot_report for package binding
# and reexport_report for its settings digest.
REPORT_RUNTIME_TOOLS = (
    'browser_render.py', 'check_environment.py', 'check_reader_edition.py', 'check_report_layout.py',
    'common.py', 'evidence_model.py', 'investigation_io.py', 'reexport_report.py',
    'report_design.py', 'report_labels.py', 'report_writer.py', 'result_report.py',
    'review_records.py', 'snapshot_report.py', 'verify_claims.py', 'write_report.py',
)
REPORT_RUNTIME_ASSETS = (
    'presentation.template.json', 'reader_edition_request.template.json', 'result_presentation.template.json',
    'theme.json', 'whitepaper.css',
)


def _invocation_record(kind):
    original = getattr(sys, 'orig_argv', None)
    if original is not None:
        return {'invocation': kind, 'argv': list(original), 'argv_scope': 'process'}
    return {'invocation': kind, 'argv': [sys.executable, *sys.argv], 'argv_scope': 'script_arguments_with_executable'}


def _relative(path, root):
    try:
        return path.relative_to(root)
    except ValueError:
        return None


def _references(report):
    """Yield only schema-declared file references, with their JSON pointers."""
    for section in ['phenomena', 'findings']:
        for index, item in enumerate(report.get(section, [])):
            for kind in ['evidence', 'figures']:
                for number, artifact in enumerate(item.get(kind, [])):
                    yield f'/{section}/{index}/{kind}/{number}', kind, artifact
    for key, artifact in report.get('numeric_claims', {}).get('artifacts', {}).items():
        token = key.replace('~', '~0').replace('/', '~1')
        yield '/numeric_claims/artifacts/'+token, 'numeric', artifact
    for index, artifact in enumerate(report.get('provenance', {}).get('artifacts', [])):
        yield f'/provenance/artifacts/{index}', 'provenance', artifact


def _runtime_files(root, *, standard):
    tools, assets = root/'tools', root/'assets'/'report'
    if not tools.is_dir() or not assets.is_dir():
        raise ValueError('Renderer source root needs tools/ and assets/report/: '+str(root))
    if standard:
        paths = [tools/name for name in REPORT_RUNTIME_TOOLS]
        paths.extend(assets/name for name in REPORT_RUNTIME_ASSETS)
    else:
        paths = sorted(tools.glob('*.py'))
        paths.extend(sorted(p for p in assets.rglob('*') if p.is_file()))
    for name in ['SKILL.md', 'skill_instructions.md']:
        if (root/name).is_file():
            paths.append(root/name)
            break
    for path in paths:
        if not path.is_file():
            raise ValueError('Missing renderer resource: '+str(path))
        if _relative(path.resolve(), root) is None:
            raise ValueError('Runtime resource escapes its source root: '+str(path))
    if not (tools/'write_report.py').is_file():
        raise ValueError('Renderer source root has no tools/write_report.py')
    for name in ['theme.json', 'whitepaper.css']:
        if not (assets/name).is_file():
            raise ValueError('Missing renderer asset: '+str(assets/name))
    return paths


def _runtime_destination(relative):
    # Preserve instruction bytes in new packages without publishing a second
    # skill entry. Never rename resources in an existing snapshot.
    if relative == Path('SKILL.md'):
        relative = Path('skill_instructions.md')
    return Path('skill')/relative


def _check_output(output, skill_root, source_root, ledger):
    if output.exists() or output.is_symlink():
        raise ValueError('Use a fresh output directory; snapshots are never overwritten: '+str(output))
    for root in {skill_root, source_root}:
        if output == root or _relative(root, output) is not None:
            raise ValueError('Output must not contain or replace a source root')
        for protected in [root/'tools', root/'assets'/'report']:
            if _relative(output, protected) is not None:
                raise ValueError('Output overlaps renderer source resources')
    if output == ledger or _relative(ledger, output) is not None:
        raise ValueError('Output must not contain or replace the original ledger')


def _verify_unchanged(hashes):
    for path, digest in hashes.items():
        if not path.is_file() or sha256(path) != digest:
            raise ValueError('An original input or source resource changed during snapshot: '+str(path))


_WIN_DRIVE_RE = re.compile(r'^[A-Za-z]:[\\/]')
_UNC_RE = re.compile(r'^\\\\[^\\/]+[\\/][^\\/]+')
_TILDE_RE = re.compile(r'^~[\\/]')
_POSIX_ABS_RE = re.compile(r'^/(?!/)')
_QUOTED_TEXT_RE = re.compile(r'''("([^"\r\n]+)"|'([^'\r\n]+)')''')
_EMBEDDED_PATH_RE = re.compile(
    r'''(?:(?<![A-Za-z0-9_])[A-Za-z]:(?:\\|/(?!/))[^\s"'`<>|;,\)\]\}]*'''
    r'''|\\\\[^\s"'`<>|;,\)\]\}\\]+[\\/][^\s"'`<>|;,\)\]\}]*'''
    r'''|(?<![A-Za-z0-9_>])~[\\/][^\s"'`<>|;,\)\]\}]*'''
    r'''|(?<![A-Za-z0-9_.:/\->])/(?:Users|home|tmp|var|opt|etc|mnt|media|private|root|usr|srv|Volumes|workspace|data|runner|github|builds)(?:/[^\s"'`<>|;,\)\]\}]*)?)'''
)
_EXECUTABLE_BASENAMES = frozenset({'python', 'python3', 'conda', 'pytest', 'bash', 'sh', 'zsh', 'pwsh', 'powershell', 'node', 'git'})
_USER_HOME_PARENT_RE = re.compile(r'^(?:[a-z]:)?/(?:users|home)$', re.IGNORECASE)
_PATH_REDACTION_SCOPE = (
    'Host absolute paths and runtime executables replaced with stable placeholders; '
    'packaged relative paths and SHA256 hashes are preserved for offline re-export.'
)


def _is_host_path(text):
    if not isinstance(text, str) or not text:
        return False
    return bool(
        _WIN_DRIVE_RE.match(text)
        or _UNC_RE.match(text)
        or _TILDE_RE.match(text)
        or (_POSIX_ABS_RE.match(text) and len(text) > 1)
    )


def _normalize_path_text(raw):
    text = str(raw).strip()
    if _UNC_RE.match(text):
        rest = text[2:].replace('\\', '/')
        parts = [p for p in rest.split('/') if p and p != '.']
        return '//' + '/'.join(parts)
    if _WIN_DRIVE_RE.match(text):
        drive = text[:2].upper()
        rest = text[2:].replace('\\', '/')
        norm = posixpath.normpath(rest)
        if not norm.startswith('/'):
            norm = '/' + norm
        return drive + norm
    if _TILDE_RE.match(text):
        rest = text[1:].replace('\\', '/')
        norm = posixpath.normpath('/' + rest.lstrip('/'))
        return '~' if norm == '/' else '~' + norm
    if _POSIX_ABS_RE.match(text):
        return posixpath.normpath(text.replace('\\', '/'))
    return text.replace('\\', '/')


def _path_key(raw):
    text = str(raw).strip()
    if os.name == 'nt' and _WIN_DRIVE_RE.match(text):
        try:
            candidate = Path(text)
            if candidate.exists():
                text = str(canonical_path(candidate, follow_symlinks=False))
        except OSError:
            pass
    norm = _normalize_path_text(text)
    if _WIN_DRIVE_RE.match(norm) or norm.startswith('//'):
        return norm.casefold()
    return norm


def _looks_like_file_basename(parent_norm, name):
    if not name or name in {'.', '..'}:
        return False
    if _USER_HOME_PARENT_RE.match(parent_norm.rstrip('/')):
        return False
    low = name.lower()
    if low in _EXECUTABLE_BASENAMES or re.fullmatch(r'python3(?:\.\d+)?', low):
        return True
    if '.' in name and not name.startswith('.') and not name.endswith('.'):
        suffix = name.rsplit('.', 1)[1]
        if 1 <= len(suffix) <= 10 and suffix.isalnum():
            return True
    return False


class _PathRedactor:
    """Deterministic host-path redactor that preserves readable file basenames."""

    def __init__(self, known_dirs=()):
        self._dir_ids = {}
        self._known_dirs = set()
        self._root_variants = []
        seen_roots = set()
        for entry in known_dirs:
            if entry is None:
                continue
            raw_variants = [str(entry)]
            try:
                p = Path(entry)
                raw_variants.append(str(p.resolve()))
                raw_variants.append(str(canonical_path(p, follow_symlinks=False)))
            except OSError:
                pass
            for variant in raw_variants:
                if not _is_host_path(variant):
                    continue
                key = _path_key(variant)
                self._known_dirs.add(key)
                norm = _normalize_path_text(variant)
                if norm not in seen_roots and len(norm) > 3:
                    seen_roots.add(norm)
                    self._root_variants.append(norm)
        self._root_variants.sort(key=len, reverse=True)
        self._root_regexes = []
        for root in self._root_variants:
            escaped = re.escape(root).replace(r'/', r'[\\/]')
            flags = re.IGNORECASE if (_WIN_DRIVE_RE.match(root) or root.startswith('//')) else 0
            pattern = re.compile(
                r'''(?<![A-Za-z0-9_])''' + escaped + r'''(?:[\\/][^\s"'`<>|;,\)\]\}]*)?''',
                flags,
            )
            self._root_regexes.append(pattern)

    def _dir_placeholder(self, dir_path):
        key = _path_key(dir_path)
        ident = self._dir_ids.get(key)
        if ident is None:
            ident = len(self._dir_ids) + 1
            self._dir_ids[key] = ident
        return f'<REDACTED_DIR_{ident}>'

    def _is_known_dir(self, raw):
        key = _path_key(raw)
        if key in self._known_dirs:
            return True
        if os.name == 'nt' and _WIN_DRIVE_RE.match(raw):
            try:
                return Path(raw).is_dir()
            except OSError:
                return False
        if os.name != 'nt' and _POSIX_ABS_RE.match(raw):
            try:
                return Path(raw).is_dir()
            except OSError:
                return False
        return False

    def redact_dir(self, path):
        raw = str(path)
        self._known_dirs.add(_path_key(raw))
        return self._dir_placeholder(raw)

    def redact_file(self, path):
        raw = str(path)
        norm = _normalize_path_text(raw)
        stripped = norm.rstrip('/')
        if not stripped or re.fullmatch(r'[A-Za-z]:', stripped):
            return self._dir_placeholder(norm)
        if '/' not in stripped:
            return f'<REDACTED_HOST_PATH_1>/{stripped}'
        parent, name = stripped.rsplit('/', 1)
        if not parent:
            parent = '/'
        elif re.fullmatch(r'[A-Za-z]:', parent):
            parent = parent + '/'
        if not name or _USER_HOME_PARENT_RE.match(parent.rstrip('/')):
            return self._dir_placeholder(stripped)
        return f'{self._dir_placeholder(parent)}/{name}'

    def redact_path_guess(self, raw):
        text = str(raw).strip()
        if not _is_host_path(text):
            return text
        if text.endswith(('/', '\\')) or self._is_known_dir(text):
            return self.redact_dir(text)
        norm = _normalize_path_text(text)
        stripped = norm.rstrip('/')
        if '/' not in stripped:
            return self.redact_dir(text)
        parent, name = stripped.rsplit('/', 1)
        if _looks_like_file_basename(parent or '/', name):
            return self.redact_file(text)
        return self.redact_dir(text)

    def redact_executable(self, value):
        if not isinstance(value, str) or not value.strip():
            return value
        if _is_host_path(value) or '/' in value or '\\' in value:
            return self.redact_file(value)
        return '<REDACTED_RUNTIME_EXECUTABLE>'

    def redact_original_path(self, path_text, resolved_path):
        if not isinstance(path_text, str):
            return path_text
        if _is_host_path(path_text) or '..' in Path(path_text.replace('\\', '/')).parts:
            return self.redact_file(resolved_path)
        return self.redact_text(path_text)

    def redact_arg(self, arg):
        if not isinstance(arg, str):
            return arg
        if arg.startswith('-') and '=' in arg:
            flag, value = arg.split('=', 1)
            return flag + '=' + self.redact_arg(value)
        if _is_host_path(arg):
            return self.redact_path_guess(arg)
        if '..' in Path(arg.replace('\\', '/')).parts:
            return self.redact_path_guess(str((Path.cwd() / arg).resolve()))
        return self.redact_text(arg)

    def redact_text(self, text):
        if not isinstance(text, str) or not text:
            return text

        def replace_quoted(match):
            quote = match.group(1)[0]
            inner = match.group(2) if match.group(2) is not None else match.group(3)
            if _is_host_path(inner):
                return quote + self.redact_path_guess(inner) + quote
            if inner.startswith('-') and '=' in inner:
                return quote + self.redact_arg(inner) + quote
            return match.group(0)

        out = _QUOTED_TEXT_RE.sub(replace_quoted, text)
        for pattern in self._root_regexes:
            out = pattern.sub(lambda m: self.redact_path_guess(m.group(0)), out)
        out = _EMBEDDED_PATH_RE.sub(lambda m: self.redact_path_guess(m.group(0)), out)
        return out


def _apply_redaction(archived, manifest, *, ledger, output, skill_root, source_root,
                     presentation_path, theme_path, audit_path):
    known_dirs = [
        output, output / 'skill', output / 'skill' / 'tools', output / 'skill' / 'assets' / 'report',
        output / 'configuration', output / 'artifacts',
        ledger.parent, skill_root, source_root, Path.cwd().resolve(),
        Path(sys.executable).resolve().parent, Path(sys.prefix).resolve(),
        Path.home().resolve(), Path(tempfile.gettempdir()).resolve(),
    ]
    for extra in (presentation_path, theme_path, audit_path):
        if extra is not None:
            known_dirs.append(Path(extra).resolve().parent)
    redactor = _PathRedactor(known_dirs)

    # Redact host paths in archived ledger.json while keeping packaged artifact
    # paths and scientific statements intact.
    if isinstance(archived.get('reproduce'), str):
        archived['reproduce'] = redactor.redact_text(archived['reproduce'])
    provenance = archived.get('provenance')
    if isinstance(provenance, dict):
        runtime = provenance.get('runtime')
        if isinstance(runtime, dict) and isinstance(runtime.get('executable'), str):
            runtime['executable'] = redactor.redact_executable(runtime['executable'])
        commands = provenance.get('commands')
        if isinstance(commands, list):
            provenance['commands'] = [
                [redactor.redact_arg(arg) for arg in cmd] if isinstance(cmd, list) else cmd
                for cmd in commands
            ]

    # Redact host paths in snapshot_manifest.json while preserving packaged
    # relative snapshot_path fields and exact SHA256 hashes for offline re-export.
    manifest['source_ledger']['path'] = redactor.redact_file(ledger)
    manifest['skill_root'] = redactor.redact_dir(skill_root)
    manifest['source_root'] = redactor.redact_dir(source_root)

    operation = manifest['snapshot_operation']
    if isinstance(operation.get('argv'), list):
        operation['argv'] = [redactor.redact_arg(arg) for arg in operation['argv']]
    if isinstance(operation.get('cwd'), str):
        operation['cwd'] = redactor.redact_dir(operation['cwd'])
    call = operation.get('call')
    if isinstance(call, dict):
        for key in ('output_dir', 'skill_root', 'source_root'):
            if isinstance(call.get(key), str):
                call[key] = redactor.redact_dir(call[key])
        for key in ('ledger_path', 'presentation_path', 'theme_path', 'export_audit_path'):
            if isinstance(call.get(key), str):
                call[key] = redactor.redact_file(call[key])

    for entry in manifest['artifacts']:
        resolved = entry['original_resolved_path']
        entry['original_path'] = redactor.redact_original_path(entry['original_path'], resolved)
        entry['original_resolved_path'] = redactor.redact_file(resolved)
        entry['source_path'] = redactor.redact_file(entry['source_path'])

    for entry in manifest['explicit_configuration']:
        entry['original_path'] = redactor.redact_file(entry['original_path'])

    edition = manifest['source_reader_edition']
    if isinstance(edition, dict) and isinstance(edition.get('audit_path'), str):
        edition['audit_path'] = redactor.redact_file(edition['audit_path'])

    for entry in manifest['runtime_resources']:
        entry['source_path'] = redactor.redact_file(entry['source_path'])

    manifest['reexport_commands'] = {
        fmt: [redactor.redact_arg(token) for token in cmd]
        for fmt, cmd in manifest['reexport_commands'].items()
    }
    manifest['path_redaction'] = {'enabled': True, 'scope': _PATH_REDACTION_SCOPE}


def snapshot(ledger_path, output_dir, skill_root=None, source_root=None,
             presentation_path=None, theme_path=None, *, export_audit_path=None,
             redact_paths=False, _invocation=None):
    """Return the manifest of a fresh, independently re-exportable snapshot.

    Existing ledger text, semantic statements, assessment and historical command
    records are retained. Only declared file paths and validation.result_path
    links change in the copied ledger. snapshot_manifest.json describes this
    operation separately and never certifies historical visual review anew.
    """
    ledger = Path(ledger_path).resolve()
    requested_output = Path(output_dir).absolute()
    if requested_output.exists() or requested_output.is_symlink():
        raise ValueError('Use a fresh output directory; snapshots are never overwritten: '+str(requested_output))
    output = requested_output.resolve()
    skill_root = Path(skill_root if skill_root is not None else DEFAULT_SKILL).resolve()
    # Historical and alternate renderers keep their own source tree. An
    # explicitly declared tool is preserved through the ledger in either case.
    standard_runtime = source_root is None and skill_root == DEFAULT_SKILL
    source_root = Path(source_root if source_root is not None else skill_root).resolve()
    _check_output(output, skill_root, source_root, ledger)
    if not ledger.is_file():
        raise ValueError('Missing source ledger: '+str(ledger))
    ledger_digest = sha256(ledger)
    report = read_json(ledger)
    if sha256(ledger) != ledger_digest:
        raise ValueError('Source ledger changed while reading')
    archived = copy.deepcopy(report)
    original_hashes = {ledger: ledger_digest}
    destinations = {}
    resource_entries, artifact_entries, explicit_configs = [], [], []

    def observe(path):
        digest = sha256(path)
        previous = original_hashes.setdefault(path, digest)
        if digest != previous:
            raise ValueError('An original input or source resource changed during snapshot: '+str(path))
        return digest

    def plan(source, destination, expected):
        if not source.is_file() or observe(source) != expected:
            raise ValueError('Missing or changed artifact; exact recorded SHA256 required: '+str(source))
        old = destinations.get(destination)
        if old is not None and old[1] != expected:
            raise ValueError('Conflicting snapshot resource destination: '+destination.as_posix())
        destinations.setdefault(destination, (source, expected))

    # Protect the code performing this operation even when a different skill
    # root was supplied. Historical code is never loaded into this process.
    for path in [Path(__file__), Path(__file__).with_name('evidence_model.py'), Path(__file__).with_name('common.py')]:
        observe(path.resolve())

    # Observe the live source as well as recovered source bytes; neither may be
    # changed by this operation. Copy only the bounded renderer dependency tree.
    for root in {skill_root, source_root}:
        for path in _runtime_files(root, standard=standard_runtime):
            observe(path.resolve())
    for path in _runtime_files(source_root, standard=standard_runtime):
        relative = path.relative_to(source_root)
        destination = _runtime_destination(relative)
        digest = observe(path.resolve())
        plan(path.resolve(), destination, digest)
        resource_entries.append({'source_path': str(path.resolve()), 'snapshot_path': destination.as_posix(), 'sha256': digest})

    originals = list(_references(report))
    # Current portable entry is independent of the historical renderer version.
    launcher = Path(__file__).with_name('reexport_report.py').resolve()
    launcher_digest = observe(launcher)
    plan(launcher, Path('reexport.py'), launcher_digest)
    resource_entries.append({'source_path': str(launcher), 'snapshot_path': 'reexport.py', 'sha256': launcher_digest})
    copies = list(_references(archived))
    canonical_paths, tool_paths = {}, {}
    for pointer, kind, artifact in originals:
        path_text, expected = artifact.get('path'), artifact.get('sha256')
        if not isinstance(path_text, str) or not path_text or not isinstance(expected, str) or not re.fullmatch(r'[0-9a-f]{64}', expected):
            raise ValueError('Every archived artifact requires a path and exact lowercase SHA256: '+pointer)
        original = (ledger.parent/path_text).resolve()
        canonical_paths.setdefault(original, Path('artifacts')/(expected+original.suffix.lower()))
        relative = _relative(original, skill_root) if kind == 'provenance' and artifact.get('role') == 'tool' else None
        if relative is not None:
            tool_paths[original] = relative
            canonical_paths[original] = _runtime_destination(relative)
    rewritten_paths = {}
    for (pointer, kind, artifact), (_, _, copied) in zip(originals, copies):
        path_text, expected = artifact.get('path'), artifact.get('sha256')
        original = (ledger.parent/path_text).resolve()
        source = original
        role = artifact.get('role') if kind == 'provenance' else kind
        relative = tool_paths.get(original)
        if relative is not None:
            candidate = source_root/relative
            # A present but mismatched historical candidate is an error. Only a
            # missing candidate permits fallback to the exact original tool.
            if candidate.exists():
                source = candidate.resolve()
                if _relative(source, source_root) is None:
                    raise ValueError('Historical tool escapes its source root: '+str(candidate))
        # One file can legitimately be both located code evidence and a tool.
        # Resolve that identity before rewriting either reference, including
        # aliases and exact historical tool recovery. Every reference's own
        # expected hash is still checked below; other evidence is never remapped.
        destination = canonical_paths[original]
        original_observed = observe(original) if original.is_file() else None
        plan(source, destination, expected)
        copied['path'] = destination.as_posix()
        old_rewrite = rewritten_paths.setdefault(path_text, copied['path'])
        if old_rewrite != copied['path']:
            raise ValueError('Ambiguous schema path has multiple archive destinations: '+path_text)
        artifact_entries.append({'pointer': pointer, 'role': role, 'original_path': path_text,
                                 'original_resolved_path': str(original), 'original_observed_sha256': original_observed,
                                 'source_path': str(source), 'snapshot_path': copied['path'], 'sha256': expected})

    settings = {}
    for usage, supplied in [('presentation', presentation_path), ('theme', theme_path)]:
        if supplied is None:
            continue
        original = Path(supplied).resolve()
        if not original.is_file():
            raise ValueError('Missing explicit '+usage+' configuration: '+str(original))
        digest = observe(original)
        settings[usage] = read_json(original)
        destination = Path('configuration')/(usage+'.json')
        plan(original, destination, digest)
        explicit_configs.append({'usage': usage, 'original_path': str(original),
                                 'snapshot_path': destination.as_posix(), 'sha256': digest,
                                 'historical_authentication': 'not_established_by_snapshot'})

    edition = {'status': 'not_checked'}
    if export_audit_path is not None:
        audit_path = Path(export_audit_path).resolve()
        audit_hash = observe(audit_path)
        audit = read_json(audit_path)
        if not isinstance(audit, dict) or json.dumps(audit.get('ledger'), sort_keys=True) != json.dumps(report, sort_keys=True):
            raise ValueError('The export audit belongs to a different ledger')
        audit_base = audit.get('ledger_base')
        if not isinstance(audit_base, str) or Path(audit_base) != ledger.parent:
            raise ValueError('The export audit belongs to a different ledger evidence base')
        trace = audit.get('presentation')
        if not isinstance(trace, dict) or 'presentation' not in trace or not isinstance(trace.get('theme'), dict):
            raise ValueError('Supply the reader export audit containing its presentation and effective theme')
        effective_theme = read_json(source_root/'assets'/'report'/'theme.json')
        overrides = settings.get('theme', {})
        if not isinstance(overrides, dict) or overrides.keys() - effective_theme.keys():
            raise ValueError('Supply a theme override for the selected renderer')
        effective_theme.update(overrides)
        expected = settings_digest(trace['presentation'], trace['theme'])
        if settings_digest(settings.get('presentation'), effective_theme) != expected:
            raise ValueError('Reader settings disagree with the export audit; supply the same --presentation and --theme used for that edition')
        edition = {'status': 'matched', 'audit_path': str(audit_path),
                   'audit_sha256': audit_hash, 'settings_sha256': expected}

    for section in ['phenomena', 'findings']:
        for item in archived.get(section, []):
            validation = item.get('validation', {})
            if 'result_path' in validation and validation['result_path'] in rewritten_paths:
                validation['result_path'] = rewritten_paths[validation['result_path']]

    invocation = copy.deepcopy(_invocation) if _invocation is not None else {
        **_invocation_record('python_api'),
        'call': {'function': 'snapshot_report.snapshot', 'ledger_path': str(ledger), 'output_dir': str(output),
                 'skill_root': str(skill_root), 'source_root': str(source_root),
                 'presentation_path': str(Path(presentation_path).resolve()) if presentation_path is not None else None,
                 'theme_path': str(Path(theme_path).resolve()) if theme_path is not None else None,
                 'export_audit_path': edition.get('audit_path')}}
    runtime_scope = ('standard report renderer, packaged checks and report assets' if standard_runtime else
                     'renderer tools and report assets selected from the historical or alternate source tree')
    invocation.update({'cwd': str(Path.cwd().resolve()),
                       'scope': ['exact byte hashes for directly declared evidence, figures, numeric and provenance artifacts',
                                 runtime_scope,
                                 'explicit presentation/theme bytes preserved; source_reader_edition records comparison with a supplied export audit',
                                 'current validator checks on the rewritten ledger without executing recovered source code',
                                 'historical assessments and commands retained as recorded; semantic truth is not certified'],
                       'visual_review': 'not_checked'})
    renderer, archived_ledger = output/'skill'/'tools'/'write_report.py', output/'ledger.json'
    commands = {fmt: [sys.executable, '-B', '-X', 'utf8', str(renderer), '--ledger', str(archived_ledger),
                      '--output', str(output/('report.'+suffix)), '--format', fmt]
                for fmt, suffix in [('html', 'html'), ('markdown', 'md'), ('json', 'json')]}
    for command in commands.values():
        for config in explicit_configs:
            command.extend(['--'+config['usage'], str(output/config['snapshot_path'])])
    manifest = {'schema_version': 1, 'created_utc': datetime.now(timezone.utc).isoformat(),
                'source_ledger': {'path': str(ledger), 'sha256': ledger_digest},
                'skill_root': str(skill_root), 'source_root': str(source_root),
                'snapshot_operation': invocation, 'artifacts': artifact_entries,
                'explicit_configuration': explicit_configs, 'source_reader_edition': edition,
                'runtime_resources': resource_entries, 'reexport_commands': commands,
                'portable_reexport': {'entrypoint': 'reexport.py', 'interpreter': 'explicitly selected current Python',
                                      'output': 'fresh directory outside package', 'example': 'python -B reexport.py --output-dir ../new_export'},
                'verification': {'original_inputs_unchanged': True, 'recorded_hashes_preserved': True,
                                 'ledger_validation': 'passed', 'visual_review': 'not_checked',
                                 'semantic_truth_verified_by_software': False}}
    if redact_paths:
        _apply_redaction(
            archived, manifest,
            ledger=ledger, output=output, skill_root=skill_root, source_root=source_root,
            presentation_path=presentation_path, theme_path=theme_path,
            audit_path=edition.get('audit_path'),
        )
    # Stage and validate away from original inputs. The final directory appears
    # only after all hash checks and schema/numerical validation have passed.
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='s_', dir=output.parent) as temporary:
        staging = Path(temporary)
        for destination, (source, digest) in destinations.items():
            target = staging/destination
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.open('rb') as reader, target.open('xb') as writer:
                for block in iter(lambda: reader.read(1024*1024), b''):
                    writer.write(block)
            if sha256(target) != digest:
                raise ValueError('Artifact changed while archiving: '+str(source))
        validate_evidence(archived, staging)
        copied_digest = hashlib.sha256((json.dumps(archived, ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode('utf-8')).hexdigest()
        manifest['archived_ledger'] = {'path': 'ledger.json', 'sha256': copied_digest}
        for name, payload in [('ledger.json', archived), ('snapshot_manifest.json', manifest)]:
            text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
            (staging/name).write_bytes(text.encode('utf-8'))
        _verify_unchanged(original_hashes)
        # Exclusive mkdir prevents replacing an output that appears during the
        # staging operation, including an empty directory on POSIX systems.
        output.mkdir()
        for child in staging.iterdir():
            os.replace(child, output/child.name)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ledger', required=True)
    parser.add_argument('--output-dir', required=True)
    parser.add_argument('--skill-root', default=str(DEFAULT_SKILL))
    parser.add_argument('--source-root', help='Previously verified historical skill source root; exact tool hashes remain mandatory')
    parser.add_argument('--presentation', help='Presentation JSON used for the source reading edition')
    parser.add_argument('--theme', help='Theme overrides used for the source reading edition')
    parser.add_argument('--export-audit', help='Original HTML/Markdown .audit.json; require matching ledger, presentation and effective theme')
    parser.add_argument('--redact-paths', action='store_true',
                        help='Replace host absolute paths and runtime executables in archived ledger and manifest with stable placeholders')
    args = parser.parse_args()
    manifest = snapshot(args.ledger, args.output_dir, args.skill_root, args.source_root, args.presentation, args.theme,
                        export_audit_path=args.export_audit,
                        redact_paths=args.redact_paths,
                        _invocation=_invocation_record('cli'))
    print(json.dumps({'snapshot_manifest': str(Path(args.output_dir).resolve()/'snapshot_manifest.json'),
                      'source_reader_edition': manifest['source_reader_edition'],
                      'reexport_commands': manifest['reexport_commands']}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
