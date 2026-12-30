#!/usr/bin/env python3
"""Cross-platform live installer for the analyze-wireless-causality skill.

Creates or verifies a live link from a target skill-discovery directory
(default: ~/.agents/skills/analyze-wireless-causality) to a local checkout:
- Windows: NTFS directory junction via `mklink /J` (no admin required)
- macOS / Linux: directory symlink via `Path.symlink_to`

Never overwrites existing non-link directories or links pointing elsewhere.
Verifies SHA256 hashes of all reusable skill files through the installed link
and prints a structured JSON summary.
"""
import argparse
import hashlib
import json
import os
import platform
import re
import stat
import subprocess
import sys
from pathlib import Path


SKILL_NAME = 'analyze-wireless-causality'
DEFAULT_SOURCE = Path(__file__).resolve().parents[1] / 'skills' / SKILL_NAME
DEFAULT_SKILL_ROOT = Path.home() / '.agents' / 'skills'
REQUIRED_FILES = (
    Path('SKILL.md'),
    Path('agents') / 'openai.yaml',
    Path('tools') / 'check_environment.py',
    Path('references') / 'tool-contracts.md',
)
EXCLUDED_RELATIVE_DIRS = {
    Path('docs'),
    Path('logs'),
    Path('results'),
    Path('tools') / 'runs',
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _is_junction(path: Path) -> bool:
    if os.name != 'nt':
        return False
    if hasattr(os.path, 'isjunction'):
        return os.path.isjunction(path)
    try:
        st = os.lstat(path)
    except OSError:
        return False
    attrs = getattr(st, 'st_file_attributes', 0)
    reparse_flag = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)
    if not (stat.S_ISDIR(st.st_mode) and (attrs & reparse_flag)):
        return False
    reparse_tag = getattr(st, 'st_reparse_tag', None)
    mount_tag = getattr(stat, 'IO_REPARSE_TAG_MOUNT_POINT', 0xA0000003)
    if reparse_tag is not None:
        return reparse_tag == mount_tag
    return not path.is_symlink()


def _is_reparse_or_symlink(path: Path) -> bool:
    return path.is_symlink() or _is_junction(path)


def _strip_win_extended_prefix(text: str) -> str:
    if os.name != 'nt':
        return text
    if text.startswith('\\\\?\\UNC\\'):
        return '\\\\' + text[8:]
    if text.startswith('\\\\?\\'):
        return text[4:]
    return text


def _read_link_target(link_path: Path) -> Path:
    raw = _strip_win_extended_prefix(os.readlink(link_path))
    target = Path(raw)
    if not target.is_absolute():
        target = link_path.parent / target
    return target.resolve()


def _norm_compare(path: Path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _is_nested(a: Path, b: Path) -> bool:
    na, nb = _norm_compare(a), _norm_compare(b)
    sep = os.sep
    return na == nb or na.startswith(nb + sep) or nb.startswith(na + sep)


def _validate_source(source: Path) -> None:
    if not source.is_dir():
        raise ValueError(f'Source skill directory does not exist: {source}')
    manifest_path = source / 'SKILL.md'
    if not manifest_path.is_file():
        raise ValueError(f'Missing source SKILL.md: {manifest_path}')
    manifest = manifest_path.read_text(encoding='utf-8')
    if not re.search(rf'(?m)^name:\s*{re.escape(SKILL_NAME)}\s*$', manifest):
        raise ValueError(f'Source SKILL.md does not declare name: {SKILL_NAME}')
    for rel in REQUIRED_FILES:
        if not (source / rel).is_file():
            raise ValueError(f'Incomplete source skill: {rel.as_posix()} is missing.')


def _iter_reusable_files(source: Path):
    """Yield source-relative Paths of reusable files, skipping excluded/ACL-sensitive dirs."""
    def walk(directory: Path):
        for entry in sorted(directory.iterdir(), key=lambda p: p.name):
            rel = entry.relative_to(source)
            if _is_reparse_or_symlink(entry):
                continue
            if entry.is_dir():
                if rel in EXCLUDED_RELATIVE_DIRS or entry.name == '__pycache__' or entry.name == '.git':
                    continue
                yield from walk(entry)
            elif entry.is_file() and entry.suffix.lower() not in {'.pyc', '.pyo'}:
                yield rel

    yield from walk(source)


def _check_hygiene(source: Path) -> dict:
    """Inspect source for leftover runtime/cache directories without failing on ACL errors."""
    warnings = []
    for rel in sorted(EXCLUDED_RELATIVE_DIRS, key=lambda p: p.as_posix()):
        candidate = source / rel
        if not os.path.lexists(candidate):
            continue
        try:
            if candidate.is_dir():
                entries = list(candidate.iterdir())
                if entries:
                    warnings.append({
                        'path': rel.as_posix(),
                        'kind': 'runtime_artifacts',
                        'detail': f'Leftover directory contains {len(entries)} item(s); excluded from verification.',
                    })
            else:
                warnings.append({
                    'path': rel.as_posix(),
                    'kind': 'unexpected_file',
                    'detail': 'Leftover runtime artifact present in skill source.',
                })
        except OSError as exc:
            warnings.append({
                'path': rel.as_posix(),
                'kind': 'acl_restricted',
                'detail': f'Could not inspect directory ({type(exc).__name__}); skipped safely.',
            })

    def scan_caches(directory: Path):
        try:
            children = sorted(directory.iterdir(), key=lambda p: p.name)
        except OSError as exc:
            rel = directory.relative_to(source).as_posix()
            warnings.append({
                'path': rel,
                'kind': 'acl_restricted',
                'detail': f'Could not inspect directory ({type(exc).__name__}); skipped safely.',
            })
            return
        for entry in children:
            rel = entry.relative_to(source)
            if rel in EXCLUDED_RELATIVE_DIRS or entry.name == '.git' or _is_reparse_or_symlink(entry):
                continue
            try:
                is_dir = entry.is_dir()
            except OSError:
                continue
            if is_dir:
                if entry.name == '__pycache__':
                    warnings.append({
                        'path': rel.as_posix(),
                        'kind': 'bytecode_cache',
                        'detail': 'Leftover __pycache__ directory in skill source.',
                    })
                else:
                    scan_caches(entry)
            elif entry.suffix.lower() in {'.pyc', '.pyo'}:
                warnings.append({
                    'path': rel.as_posix(),
                    'kind': 'bytecode_file',
                    'detail': 'Leftover Python bytecode file in skill source.',
                })

    scan_caches(source)
    return {'checked': True, 'clean': len(warnings) == 0, 'warnings': warnings}


def _create_link(link_path: Path, source: Path) -> str:
    if os.name == 'nt':
        completed = subprocess.run(
            ['cmd', '/c', 'mklink', '/J', str(link_path), str(source)],
            capture_output=True,
            text=True,
            errors='replace',
            check=False,
        )
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or '').strip()
            raise RuntimeError(f'Failed to create Windows directory junction at {link_path}: {detail}')
        return 'junction'
    link_path.symlink_to(source, target_is_directory=True)
    return 'symlink'


def install_skill(
    source_path: Path,
    skill_root: Path,
    *,
    verify_only: bool = False,
    check_hygiene: bool = False,
) -> dict:
    source = Path(source_path).expanduser().resolve()
    root_abs = Path(os.path.abspath(Path(skill_root).expanduser()))
    # Resolve existing parent chain so symlinked temp dirs (e.g. macOS /var -> /private/var) stay canonical.
    probe = root_abs
    tail = []
    while not probe.exists() and probe.parent != probe:
        tail.append(probe.name)
        probe = probe.parent
    resolved_root = probe.resolve()
    for part in reversed(tail):
        resolved_root = resolved_root / part
    link_path = resolved_root / SKILL_NAME

    if _is_nested(source, link_path):
        raise ValueError('The source and destination must be separate directories, without nesting.')

    _validate_source(source)

    created = False
    if not os.path.lexists(link_path):
        if verify_only:
            raise ValueError(f'The skill is not installed at {link_path}')
        resolved_root.mkdir(parents=True, exist_ok=True)
        link_type = _create_link(link_path, source)
        created = True
    else:
        if _is_junction(link_path):
            link_type = 'junction'
        elif link_path.is_symlink():
            link_type = 'symlink'
        else:
            raise ValueError(
                f'Destination already exists and is not a link or junction; nothing was replaced: {link_path}'
            )

    actual_target = _read_link_target(link_path)
    if _norm_compare(actual_target) != _norm_compare(source):
        raise ValueError(
            f'The existing {link_type} points elsewhere ({actual_target}); nothing was replaced: {link_path}'
        )

    files = list(_iter_reusable_files(source))
    if not files:
        raise ValueError('No reusable source files found.')
    for rel in files:
        source_file = source / rel
        linked_file = link_path / rel
        if not linked_file.is_file():
            raise ValueError(f'Linked file missing via {link_type}: {rel.as_posix()}')
        if _sha256(source_file) != _sha256(linked_file):
            raise ValueError(f'File SHA256 mismatch or concurrent edit: {rel.as_posix()}')

    hygiene = _check_hygiene(source) if check_hygiene else {'checked': False, 'clean': None, 'warnings': []}
    return {
        'status': 'installed' if created else 'verified',
        'skill': SKILL_NAME,
        'platform': platform.system().lower(),
        'link_type': link_type,
        'global_entry': str(link_path),
        'source': str(source),
        'files_verified': len(files),
        'update_mode': 'live-local-checkout',
        'hygiene': hygiene,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--source',
        default=str(DEFAULT_SOURCE),
        help='Path to the skill directory (default: skills/analyze-wireless-causality in this checkout)',
    )
    parser.add_argument(
        '--skill-root',
        default=str(DEFAULT_SKILL_ROOT),
        help='Target directory where skills are discovered (default: ~/.agents/skills)',
    )
    parser.add_argument(
        '--verify-only',
        action='store_true',
        help='Verify an existing link/junction and SHA256 hashes without creating anything',
    )
    parser.add_argument(
        '--check-hygiene',
        action='store_true',
        help='Warn about leftover logs, results, or bytecode caches in source without failing on ACL errors',
    )
    args = parser.parse_args(argv)
    try:
        result = install_skill(
            Path(args.source),
            Path(args.skill_root),
            verify_only=args.verify_only,
            check_hygiene=args.check_hygiene,
        )
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({'status': 'error', 'error': str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
