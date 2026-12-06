"""Small fixes between releases: replace a few files of the installed add-on in place.

A fix ("patch") belongs to one add-on version and is described by patches/<version>.json in the
GitHub repository (written by patch.py):

    {"version": "1.27.0", "patch": 2, "commit": "<40 hex>", "notes": "...",
     "files": {"tools/cosmetics.py": "sha256:...", "frostbite_importer/npcs_ui.py": "sha256:..."}}

Patches are cumulative: patch 2 lists every file changed since the release, so only the newest one
is installed. The app downloads each file at that commit into a folder and asks Blender to install
it (POST /addon-patch); this module checks everything before changing a file and keeps the files
it replaces in .patch-backup so a failed write is rolled back.

Tool files (tools/...) take effect on the next import, since every import starts the tools fresh.
Add-on files (frostbite_importer/...) need a Blender restart.

No bpy here, so it runs and is tested outside Blender.
"""
import hashlib
import json
import os
import re
import shutil
from pathlib import Path

STATE = 'patch.json'
BACKUP = '.patch-backup'
# Only Python and JSON, only one folder deep, never the updaters themselves or the manifest.
ALLOWED = re.compile(r'^(tools/[A-Za-z0-9_]+\.(py|json)|frostbite_importer/[A-Za-z0-9_]+\.py)$')
NEVER = {'frostbite_importer/addon_update.py', 'frostbite_importer/addon_patch.py', 'frostbite_importer/__init__.py'}
MAX_FILES = 64
MAX_BYTES = 32 * 1024 * 1024


def installed(target):
    """The installed patch: {'version': ..., 'patch': n, 'notes': ...} or patch 0."""
    try:
        state = json.loads((Path(target) / STATE).read_text(encoding='utf-8'))
        if isinstance(state, dict) and isinstance(state.get('patch'), int):
            return state
    except (OSError, ValueError):
        pass
    return {'patch': 0}


def destination(target, path):
    """Where a repository path lives in the installed add-on."""
    if path.startswith('frostbite_importer/'):
        return Path(target) / path.split('/', 1)[1]
    return Path(target) / path


def check(manifest, current_version):
    """The manifest's files after validation; raises ValueError."""
    if not isinstance(manifest, dict):
        raise ValueError('The fix description is not a JSON object')
    if manifest.get('version') != current_version:
        raise ValueError('This fix is for add-on %s, not %s' % (manifest.get('version'), current_version))
    if not isinstance(manifest.get('patch'), int) or manifest['patch'] < 1:
        raise ValueError('The fix has no number')
    if not re.fullmatch(r'[0-9a-f]{40}', str(manifest.get('commit', ''))):
        raise ValueError('The fix has no commit')
    files = manifest.get('files')
    if not isinstance(files, dict) or not 0 < len(files) <= MAX_FILES:
        raise ValueError('The fix lists no files or too many')
    for path, digest in files.items():
        if not isinstance(path, str) or not ALLOWED.fullmatch(path) or path in NEVER:
            raise ValueError('The fix may not change %s' % path)
        if not isinstance(digest, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', digest):
            raise ValueError('The fix has no checksum for %s' % path)
    return files


def install(manifest, folder, current_version, target):
    """Install the files the app downloaded into folder (same relative paths as the manifest).

    Returns {'patch': n, 'restart': bool}. Nothing is changed unless every file checks out."""
    target, folder = Path(target).resolve(), Path(folder).resolve()
    files = check(manifest, current_version)
    if not (target / 'blender_manifest.toml').is_file():
        raise ValueError('Installed add-on manifest is missing')
    if manifest['patch'] <= installed(target)['patch']:
        raise ValueError('Fix %d or newer is already installed' % manifest['patch'])
    data, total = {}, 0
    for path, digest in files.items():
        source = (folder / path).resolve()
        if folder not in source.parents:
            raise ValueError('Unsafe path %s' % path)
        blob = source.read_bytes()
        total += len(blob)
        if total > MAX_BYTES:
            raise ValueError('The fix is too large')
        if 'sha256:' + hashlib.sha256(blob).hexdigest() != digest:
            raise ValueError('Checksum mismatch for %s' % path)
        if path.endswith('.py'):
            try:
                compile(blob, path, 'exec')  # refuse a file that would not even load
            except SyntaxError as error:
                raise ValueError('%s does not load: %s' % (path, error)) from None
        else:
            json.loads(blob)
        data[path] = blob
    backup = target / BACKUP
    shutil.rmtree(backup, ignore_errors=True)
    backup.mkdir()
    done = []
    try:
        for path, blob in data.items():
            dest = destination(target, path)
            saved = backup / path
            saved.parent.mkdir(parents=True, exist_ok=True)
            if dest.is_file():
                shutil.copy2(dest, saved)
            temp = dest.with_name(dest.name + '.patch-new')
            temp.write_bytes(blob)
            done.append((dest, saved))
            os.replace(temp, dest)
    except BaseException:
        for dest, saved in reversed(done):
            try:
                if saved.is_file():
                    shutil.copy2(saved, dest)
                elif dest.is_file():
                    dest.unlink()
                dest.with_name(dest.name + '.patch-new').unlink(missing_ok=True)
            except OSError:
                pass
        raise
    state = {'version': current_version, 'patch': manifest['patch'], 'commit': manifest['commit'],
             'notes': str(manifest.get('notes', ''))[:2000], 'files': sorted(files)}
    (target / STATE).write_text(json.dumps(state, indent=1), encoding='utf-8')
    return {'patch': manifest['patch'], 'restart': any(p.startswith('frostbite_importer/') for p in files)}
