"""Runs outside Blender with the system Python and drives aura-plugin-frostbite's tools.

    python bridge.py discover --tools TOOLS --game GAME --out maps.json
    python bridge.py import --tools TOOLS --reader READER --game GAME --mod MOD
                            --package PACKAGE --job JOB [--texture-size N] [--keep] [--bfn-types NAMES]
                            [--effects none|ambient|all] [--no-decals] [--game-modes]
    python bridge.py cosmetics-discover --tools TOOLS --game GAME --out cosmetics.json
    python bridge.py props-discover --tools TOOLS --game GAME --out props.json  (props-import as cosmetics-import)
    python bridge.py npcs-discover --tools TOOLS --game GAME --out npcs.json  (npcs-import as cosmetics-import)
    python bridge.py effects-discover --tools TOOLS --game GAME --out effects.json  (effects-import as cosmetics-import)
    python bridge.py icons --tools TOOLS --reader READER --game GAME --items REQUESTS.json --icons-dir DIR --out result.json
    python bridge.py animations-discover --tools TOOLS --game GAME --out clips.json
    python bridge.py animations-import --tools TOOLS --game GAME --items ITEMS.json --job JOB
    python bridge.py cosmetics-import --tools TOOLS --reader READER --game GAME --items ITEMS.json
                            --job JOB [--texture-size N] [--keep] [--bfn-types NAMES]

Battle for Neighborville also needs AURA_BFN_KEY (the initfs key, hex) in the environment.

Writes JOB/progress.json while running and JOB/result.json at the end.
The converted map lands in JOB/assets and JOB/scene.json.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import time
import sys
from pathlib import Path


def write_json(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, indent=2), encoding='utf-8')
    for attempt in range(20):
        try:
            tmp.replace(path)
            return
        except PermissionError:  # Windows refuses while Blender is reading the old file
            if attempt == 19:
                raise
            time.sleep(0.05)


def physical_memory():
    """Installed RAM in bytes (Windows), or None."""
    if os.name != 'nt':
        return None
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [('length', ctypes.c_uint32), ('load', ctypes.c_uint32), ('total', ctypes.c_uint64),
                    ('available', ctypes.c_uint64), ('page_total', ctypes.c_uint64), ('page_free', ctypes.c_uint64),
                    ('virtual_total', ctypes.c_uint64), ('virtual_free', ctypes.c_uint64), ('extended', ctypes.c_uint64)]
    status = Status(length=ctypes.sizeof(Status))
    return status.total if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else None


def texture_limit(size):
    """The largest texture side for a --texture-size value ('auto' starts at 1024)."""
    return 1024 if str(size).lower() == 'auto' else int(size)


def texture_env(size):
    """The texture decoder's environment for a --texture-size value. Auto keeps 1024 unless the decoded textures
    would need more than an eighth of this PC's memory (Blender holds them all, and a render briefly holds them
    twice); then the reader lowers the whole set to 512 or 256 (reader/main.cpp)."""
    env = dict(os.environ, AURA_IMPORT_TEXTURE_SIZE=str(texture_limit(size)))
    if str(size).lower() == 'auto':
        total = physical_memory() or 16 << 30
        env['AURA_IMPORT_TEXTURE_BUDGET_MB'] = str(max(1024, total // 8 >> 20))
    return env


def decoded_limit(textures):
    """{'texture_limit', 'texture_limit_requested'} from the reader's textures.json, when Auto lowered the size."""
    try:
        info = json.loads((textures / 'textures.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if info.get('size_limit') and info.get('size_limit') != info.get('requested_limit'):
        return {'texture_limit': info['size_limit'], 'texture_limit_requested': info['requested_limit']}
    return {}


def discover(args):
    sys.path.insert(0, str(args.tools))
    from editor_bridge import discover as find
    write_json(args.out, {'ok': True, 'maps': find(args.game)})


def steps(job):
    """progress(message, step) and run(command, stage, step, allowed, env) writing into job."""
    job.mkdir(parents=True, exist_ok=True)

    def progress(message, step):
        try:
            write_json(job / 'progress.json', {'message': message, 'step': step, 'steps': 3})
        except OSError:
            pass  # progress is only shown in the panel; never fail an import over it

    def run(command, stage, step, allowed=(0,), env=None):
        progress(stage, step)
        log_path = job / (stage.split()[0].lower() + '.log')
        with log_path.open('w', encoding='utf-8') as log:
            code = subprocess.run([str(c) for c in command], env=env, stdout=log, stderr=subprocess.STDOUT,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).returncode
        if code not in allowed:
            tail = log_path.read_text(encoding='utf-8', errors='replace').strip().splitlines()[-1:]
            raise RuntimeError('%s failed: %s (log: %s)' % (stage, tail[0] if tail else 'exit %d' % code, log_path))
        return code
    return progress, run


def cosmetics_discover(args):
    sys.path.insert(0, str(args.tools))
    import cosmetics
    write_json(args.out, dict(cosmetics.discover(args.game, extras=True), ok=True))  # with tattoos and emotes


def props_discover(args):
    sys.path.insert(0, str(args.tools))
    import props
    write_json(args.out, dict(props.discover(args.game), ok=True))


def npcs_discover(args):
    sys.path.insert(0, str(args.tools))
    import npcs
    write_json(args.out, dict(npcs.discover(args.game), ok=True))


def effects_discover(args):
    sys.path.insert(0, str(args.tools))
    import effects
    write_json(args.out, dict(effects.discover(args.game), ok=True))


def explorer(args):
    """Game file explorer (see tools/explorer.py): list every file, look inside one, export a selection, or
    find the mesh variation databases (texture tables) for meshes sent to Blender."""
    sys.path.insert(0, str(args.tools))
    import explorer as tool
    if args.action == 'explorer-list':
        result = tool.listing(args.game)
    elif args.action == 'explorer-inspect':
        result = tool.inspect(args.game, args.name, args.reader)
    elif args.action == 'explorer-meshes':
        result = {'variation_dbs': tool.mesh_tables(args.game, json.loads(args.items.read_text(encoding='utf-8')))}
    elif args.action == 'explorer-sounds':
        result = tool.sounds(args.game)
    elif args.action == 'explorer-sound-export':
        result = tool.export_sounds(args.game, json.loads(args.items.read_text(encoding='utf-8')), args.dest)
    elif args.action == 'explorer-text':
        result = tool.text(args.game, args.language)
    elif args.action == 'explorer-text-export':
        result = tool.export_text(args.game, args.dest)
    else:
        items = json.loads(args.items.read_text(encoding='utf-8'))
        result = tool.export(args.game, items, args.reader, args.dest, texture_limit(args.texture_size))
    write_json(args.out, dict(result, ok=True))


def icons(args):
    """Game UI icons for characters, NPCs and cosmetics, as PNGs (see tools/icons.py)."""
    sys.path.insert(0, str(args.tools))
    import icons as tool
    requests = json.loads(args.items.read_text(encoding='utf-8'))
    write_json(args.out, dict(tool.run(args.game, requests, args.reader, args.icons_dir), ok=True))


def animations_discover(args):
    sys.path.insert(0, str(args.tools))
    import animations
    write_json(args.out, dict(animations.discover(args.game), ok=True))


def animations_import(args):
    """Chosen clips -> one decoded clip JSON each, for the add-on to put on a rigged character."""
    job = args.job
    progress, run = steps(job)
    clips = job / 'clips'
    run([sys.executable, args.tools / 'animations.py', 'export', '--game', args.game, '--items', args.items,
         '--out', clips], 'Decoding clips', 1)
    report = json.loads((clips / 'clips.report.json').read_text(encoding='utf-8'))
    progress('Import complete', 3)
    return {'ok': True, 'clips': report['clips'], 'errors': len(report['errors']),
            'error_details': report['errors'][:5]}


def props_import(args):
    """Chosen props -> textures -> meshes laid out in a row."""
    return cosmetics_import(args, 'props.py')


def npcs_import(args):
    """Chosen NPC bundles -> textures -> meshes rigged to the NPC's skeleton."""
    return cosmetics_import(args, 'npcs.py')


def effects_import(args):
    """Chosen effects -> textures -> particle data the add-on plays back with Geometry Nodes."""
    return cosmetics_import(args, 'effects.py')


def cosmetics_import(args, tool='cosmetics.py'):
    """Chosen cosmetic bundles -> textures -> meshes placed where the character's skeleton expects them."""
    job = args.job
    progress, run = steps(job)
    tools, game = args.tools, args.game
    exported, textures, assets, scene = job / 'export', job / 'textures', job / 'assets', job / 'scene.json'
    command = [sys.executable, tools / tool, 'export', '--game', game, '--items', args.items, '--out', exported]
    if (game / 'PVZBattleforNeighborville.exe').is_file():
        if not os.environ.get('AURA_BFN_KEY'):
            raise ValueError('Battle for Neighborville needs its initfs key (add-on preferences)')
        if not args.bfn_types or not args.bfn_types.is_file():
            raise ValueError('Battle for Neighborville needs its type name table (add-on preferences)')
        command += ['--names', args.bfn_types]
    run(command, 'Reading archives', 1)
    run([args.reader, '--textures', exported, textures], 'Decoding textures', 2, (0, 3), texture_env(args.texture_size))
    run([sys.executable, tools / tool, 'convert', '--export', exported, '--textures', textures,
         '--assets', assets, '--out', scene], 'Converting meshes', 3)
    report = json.loads(scene.with_suffix('.report.json').read_text(encoding='utf-8'))
    limited = decoded_limit(textures)
    if not args.keep:
        shutil.rmtree(exported, ignore_errors=True)
        shutil.rmtree(textures, ignore_errors=True)
    progress('Import complete', 3)
    return {'ok': True, 'scene': str(scene), 'assets': str(assets), 'errors': len(report.get('errors', [])),
            'meshes': report.get('meshes'), 'effects': report.get('effects'), 'clips': report.get('clips', []),
            **limited}


def run_import(args):
    job = args.job
    progress, run = steps(job)

    tools, game = args.tools, args.game
    # 'Level_X@1-night': one map of a level file and its time of day (tools/variants.py).
    package, _, variant = args.package.partition('@')
    if variant and not re.fullmatch(r'[0-9a-z-]+', variant):
        raise ValueError('Invalid map variant')
    mapname = package.rstrip('/').split('/')[-1]
    if not re.fullmatch(r'[A-Za-z0-9_-]+', mapname):
        raise ValueError('Invalid map package name')
    exported, textures, assets, scene = job / 'export', job / 'textures', job / 'assets', job / 'scene.json'
    gw1 = (game / 'PVZ.Main_Win64_Retail.exe').is_file() or (game / 'xenon-view.json').is_file()  # PC or Xbox 360 view
    # GW1 shares GW2's archive family and converter; gw1.py adapts its texture headers.
    gw2 = gw1 or (game / 'GW2.Main_Win64_Retail.exe').is_file()
    bfn = (game / 'PVZBattleforNeighborville.exe').is_file()
    if bfn:
        # The initfs key travels in the environment, not on the command line.
        if not os.environ.get('AURA_BFN_KEY'):
            raise ValueError('Battle for Neighborville needs its initfs key (add-on preferences)')
        if not args.bfn_types or not args.bfn_types.is_file():
            raise ValueError('Battle for Neighborville needs its type name table (add-on preferences)')
        run([sys.executable, tools / 'bfn.py', '--game', game, '--map', package, '--out', exported,
             '--names', args.bfn_types], 'Reading archives', 1)
    elif gw2:
        run([sys.executable, tools / ('gw1.py' if gw1 else 'gw2.py'), '--game', game, '--map', package,
             '--out', exported], 'Reading archives', 1)
    else:
        run([args.reader, game, args.mod, exported], 'Reading archives', 1)
    run([args.reader, '--textures', exported, textures], 'Decoding textures', 2, (0, 3), texture_env(args.texture_size))
    limited = decoded_limit(textures)
    # Map settings reach the converters through their environment (tools/bfn_map_effects.py, convert.decals_on).
    settings = dict(os.environ, AURA_MAP_EFFECTS=args.effects, AURA_MAP_DECALS='0' if args.no_decals else '1')
    if bfn:
        command = [sys.executable, tools / 'convert_legacy.py', '--export', exported, '--textures', textures,
                   '--assets', assets, '--out', scene, '--level', package]
        if variant:
            command += ['--variant', variant]
        if args.game_modes:
            command.append('--everything')
        run(command, 'Converting geometry', 3, (0,), settings)
    else:
        converter = 'gw2_convert.py' if gw2 else 'convert.py'
        command = [sys.executable, tools / converter, '--export', exported, '--textures', textures,
                   '--assets', assets, '--out', scene, '--map', mapname]
        if variant and gw2:
            command += ['--variant', variant]
        run(command, 'Converting geometry', 3, (0, 1), settings)
    report = json.loads(scene.with_suffix('.report.json').read_text(encoding='utf-8'))
    if not args.keep:
        shutil.rmtree(exported, ignore_errors=True)
        shutil.rmtree(textures, ignore_errors=True)
    progress('Import complete', 3)
    return {'ok': True, 'scene': str(scene), 'assets': str(assets), 'errors': len(report.get('errors', [])),
            'placements': report.get('placements'), 'meshes': report.get('meshes'), 'textures': report.get('textures'),
            **limited}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('action', choices=('discover', 'import', 'cosmetics-discover', 'cosmetics-import',
                                      'props-discover', 'props-import', 'animations-discover', 'animations-import',
                                      'npcs-discover', 'npcs-import', 'icons', 'effects-discover', 'effects-import',
                                      'explorer-list', 'explorer-inspect', 'explorer-export', 'explorer-meshes',
                                      'explorer-sounds', 'explorer-sound-export', 'explorer-text', 'explorer-text-export'))
    p.add_argument('--tools', type=Path, required=True)
    p.add_argument('--game', type=Path, required=True)
    p.add_argument('--out', type=Path)
    p.add_argument('--reader', type=Path)
    p.add_argument('--mod', type=Path)
    p.add_argument('--package')
    p.add_argument('--job', type=Path)
    p.add_argument('--texture-size', type=lambda v: v.lower() if v.lower() == 'auto' else str(int(v)), default='auto',
                   help="largest texture side, or auto: 1024, lowered for maps too big for this PC's memory")
    p.add_argument('--keep', action='store_true')
    p.add_argument('--effects', choices=('none', 'ambient', 'all'), default='ambient',
                   help='import: map effects to place (all: also those gameplay starts)')
    p.add_argument('--no-decals', action='store_true', help='import: leave out decal volumes and terrain decals')
    p.add_argument('--game-modes', action='store_true', help='import: Battle for Neighborville game-mode sub-levels too')
    p.add_argument('--bfn-types', type=Path, help='Battle for Neighborville type name table (frosty_types.ps1)')
    p.add_argument('--items', type=Path, help='cosmetics-import: JSON list of items from cosmetics-discover')
    p.add_argument('--icons-dir', type=Path, help='icons: folder for the PNGs')
    p.add_argument('--name', help='explorer-inspect: the file to look at')
    p.add_argument('--dest', type=Path, help='explorer-export: the folder to save into')
    p.add_argument('--language', help='explorer-text: the language to list (default English)')
    args = p.parse_args()
    if (args.tools / 'gw1_x360.py').is_file():
        # An Xbox 360 GW1 disc and its packs: every tool reads them through their PC-layout view.
        sys.path.insert(0, str(args.tools))
        import gw1_x360
        try:
            args.game = gw1_x360.game_root(args.game)
        except (OSError, ValueError) as error:
            print('Xbox 360 game folder:', error, file=sys.stderr)
    if args.action.endswith('discover') or args.action == 'icons' or args.action.startswith('explorer-'):
        try:
            {'discover': discover, 'cosmetics-discover': cosmetics_discover, 'props-discover': props_discover,
             'animations-discover': animations_discover, 'npcs-discover': npcs_discover, 'icons': icons,
             'effects-discover': effects_discover, 'explorer-list': explorer, 'explorer-inspect': explorer,
             'explorer-export': explorer, 'explorer-meshes': explorer, 'explorer-sounds': explorer,
             'explorer-sound-export': explorer, 'explorer-text': explorer, 'explorer-text-export': explorer}[args.action](args)
        except Exception as error:
            write_json(args.out, {'ok': False, 'error': str(error)})
            return 1
        return 0
    try:
        result = {'import': run_import, 'cosmetics-import': cosmetics_import, 'props-import': props_import,
                  'animations-import': animations_import, 'npcs-import': npcs_import,
                  'effects-import': effects_import}[args.action](args)
        code = 0
    except Exception as error:
        result, code = {'ok': False, 'error': str(error)}, 1
    write_json(args.job / 'result.json', result)
    return code


if __name__ == '__main__':
    raise SystemExit(main())
