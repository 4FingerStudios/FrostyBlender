"""Publish a small fix for the current add-on version, without a new release.

    python patch.py "Berzerker gets All-Star's animations"          (dry run: shows what would ship)
    python patch.py "Berzerker gets All-Star's animations" --push   (commits patches/<version>.json and pushes)

Commit and push the fix itself first. This lists every tool and add-on file changed since the release tag
(v<version>), writes their checksums to patches/<version>.json and pushes that file. The app finds it, downloads
those files at the fix's commit and has Blender install them (frostbite_importer/addon_patch.py). Patches are
cumulative, so each one carries every change since the release.

Only Python/JSON files in tools/ and frostbite_importer/ can ship this way (not __init__.py, the updaters, the
manifest, the reader or the app). Anything else needs a full release (build.py).
"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'frostbite_importer'))
import addon_patch  # noqa: E402
from build import DEV_ONLY, DEV_TOOLS, SECRET, version  # noqa: E402

AUTHOR = ['-c', 'user.name=4FingerStudios', '-c', 'user.email=159393662+4FingerStudios@users.noreply.github.com']


def git(*args, binary=False):
    out = subprocess.run(['git', *args], cwd=ROOT, check=True, capture_output=True).stdout
    return out if binary else out.decode('utf-8').strip()


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('notes', help='One line for players: what the fix does')
    p.add_argument('--push', action='store_true', help='Commit patches/<version>.json and push it')
    a = p.parse_args()
    ver = version()
    tag = 'v' + ver
    try:
        git('rev-parse', '--verify', tag + '^{commit}')
    except subprocess.CalledProcessError:
        raise SystemExit('No release tag %s: release this version first' % tag)
    head = git('rev-parse', 'HEAD')
    if git('status', '--porcelain', '--', 'tools', 'frostbite_importer'):
        raise SystemExit('Commit the fix first: tools/ or frostbite_importer/ has uncommitted changes')
    git('fetch', '--quiet', 'origin', 'main')
    if subprocess.run(['git', 'merge-base', '--is-ancestor', head, 'origin/main'], cwd=ROOT).returncode:
        raise SystemExit('Push the fix first: HEAD is not on origin/main (players download files at its commit)')

    changed, blocked = [], []
    for line in git('diff', '--name-status', tag, head).splitlines():
        status, path = line.split('\t')[0], line.split('\t')[-1]
        if path.startswith('patches/'):
            continue
        name = path.split('/')[-1]
        dev = (path.startswith('frostbite_importer/') and path.split('/')[1] in DEV_ONLY) or \
              (path.startswith('tools/') and name in DEV_TOOLS)
        if dev or not path.startswith(('tools/', 'frostbite_importer/')):
            continue  # not in the player's add-on: dev files, the app, the reader, scratch
        if status.startswith('D') or not addon_patch.ALLOWED.fullmatch(path) or path in addon_patch.NEVER:
            blocked.append(path)
        else:
            changed.append(path)
    if blocked:
        raise SystemExit('These changes need a full release (build.py): ' + ', '.join(blocked))
    if not changed:
        raise SystemExit('Nothing changed in the add-on since %s' % tag)

    files = {}
    for path in sorted(changed):
        blob = git('show', '%s:%s' % (head, path), binary=True)
        if SECRET.search(blob.decode('utf-8', errors='ignore')):
            raise SystemExit('Refusing to ship %s: it looks like it holds a BFN key' % path)
        files[path] = 'sha256:' + hashlib.sha256(blob).hexdigest()
    target = ROOT / 'patches' / (ver + '.json')
    previous = json.loads(target.read_text(encoding='utf-8'))['patch'] if target.is_file() else 0
    manifest = {'version': ver, 'patch': previous + 1, 'commit': head, 'notes': a.notes, 'files': files}
    addon_patch.check(manifest, ver)
    print('Fix %d for add-on %s at %s:' % (manifest['patch'], ver, head[:7]))
    for path in files:
        print('  ' + path)
    if not a.push:
        print('Dry run. Add --push to publish it.')
        return 0
    target.parent.mkdir(exist_ok=True)
    target.write_text(json.dumps(manifest, indent=1) + '\n', encoding='utf-8')
    git('add', str(target.relative_to(ROOT)))
    git(*AUTHOR, 'commit', '-m', 'Fix %d for %s: %s' % (manifest['patch'], ver, a.notes))
    git('push', 'origin', 'HEAD:main')
    print('Published. Players get it from the app (Settings > Get fixes).')
    return 0


if __name__ == '__main__':
    sys.exit(main())
