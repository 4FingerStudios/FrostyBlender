"""Plugins: small Python add-ons for FrostyBlender that anyone can write.

A plugin is a folder in %LOCALAPPDATA%/FrostyBlender/plugins/<id>/ holding

    plugin.json   {"name": "...", "version": "1.0.0", "author": "...", "description": "...", "api": 1}
    plugin.py     def register(fb): ...        (optional: def unregister(): ...)

The app's Plugins page installs plugins from a .zip and switches them on and off (plugins/enabled.json);
Blender notices within a second and reloads them. `fb` is the plugin's handle (Api below):

    fb.on_import(fn)                 fn(event) after every finished import, from the app or a sidebar tab;
                                     event.kind ('maps', 'cosmetics', 'npcs', 'props', 'effects', 'animations'),
                                     event.status (the tab's 'Done: ...' line), event.objects (what it added)
    fb.add_button(label, fn, ...)    a button in the sidebar's Plugins tab; fn(context)
    fb.folder                        the plugin's own folder (for its data files)
    fb.log(text)                     a line in the Plugins tab and Blender's console

Plugins run with Blender's full rights, like any Blender add-on. The app says so before enabling one.
See PLUGINS.md for a full example.
"""
import importlib.util
import json
import re
import sys
import traceback
from pathlib import Path

import bpy

API = 1
ID = re.compile(r'^[a-z0-9][a-z0-9_-]{0,47}$')
KINDS = ('maps', 'cosmetics', 'npcs', 'props', 'effects', 'animations')
_loaded = {}  # id -> Api
_stamp = [None]
_tabs = {}  # kind -> names of the objects in the scene when the import started


def folder():
    from .app_link import link_dir
    return link_dir() / 'plugins'


class ImportEvent:
    def __init__(self, kind, status, objects):
        self.kind, self.status, self.objects = kind, status, objects

    def __repr__(self):
        return '<ImportEvent %s, %d objects>' % (self.kind, len(self.objects))


class Api:
    def __init__(self, pid, manifest, path):
        self.id, self.manifest, self.folder = pid, manifest, path
        self.name = str(manifest.get('name') or pid)
        self.hooks, self.buttons, self.lines = [], [], []
        self.module, self.error = None, ''

    def on_import(self, fn):
        self.hooks.append(fn)
        return fn

    def add_button(self, label, fn, description='', icon='PLUGIN'):
        self.buttons.append({'label': str(label), 'fn': fn, 'description': str(description), 'icon': str(icon)})

    def log(self, text):
        text = str(text)
        print('[FrostyBlender plugin %s] %s' % (self.id, text))
        self.lines = (self.lines + [text])[-5:]
        _redraw()

    def fail(self, where):
        self.error = '%s: %s' % (where, traceback.format_exc(limit=3).strip().splitlines()[-1])
        print('[FrostyBlender plugin %s] %s failed:\n%s' % (self.id, where, traceback.format_exc()))
        _redraw()


def _redraw():
    for window in getattr(bpy.context.window_manager, 'windows', []):
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def manifest(path):
    data = json.loads((path / 'plugin.json').read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError('plugin.json is not an object')
    return data


def enabled():
    try:
        data = json.loads((folder() / 'enabled.json').read_text(encoding='utf-8'))
        return [p for p in data if isinstance(p, str) and ID.fullmatch(p)] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _stamp_now():
    """Changes when enabled.json or any plugin file changes."""
    root = folder()
    if not root.is_dir():
        return None
    parts = []
    for path in sorted(root.glob('*/plugin.*')) + [root / 'enabled.json']:
        try:
            parts.append((str(path), path.stat().st_mtime_ns))
        except OSError:
            pass
    return tuple(parts)


def unload():
    for api in list(_loaded.values()):
        unregister = getattr(api.module, 'unregister', None)
        if unregister:
            try:
                unregister()
            except Exception:
                api.fail('unregister')
        sys.modules.pop('frostyblender_plugin_' + api.id.replace('-', '_'), None)
    _loaded.clear()


def load():
    unload()
    root = folder()
    for pid in enabled():
        path = root / pid
        if not (path / 'plugin.py').is_file():
            continue
        try:
            info = manifest(path)
        except (OSError, ValueError) as error:
            info = {'name': pid}
            api = _loaded[pid] = Api(pid, info, path)
            api.error = 'plugin.json: %s' % error
            continue
        api = _loaded[pid] = Api(pid, info, path)
        if int(info.get('api', 1)) > API:
            api.error = 'Needs a newer FrostyBlender add-on (plugin API %s)' % info.get('api')
            continue
        name = 'frostyblender_plugin_' + pid.replace('-', '_')
        try:
            spec = importlib.util.spec_from_file_location(name, path / 'plugin.py')
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
            api.module = module
            if hasattr(module, 'register'):
                module.register(api)
        except Exception:
            sys.modules.pop(name, None)
            api.fail('load')
    _write_status()
    _redraw()


def _write_status():
    """plugins/status.json tells the app which plugins Blender loaded and why one failed."""
    try:
        root = folder()
        if root.is_dir():
            status = {pid: {'error': api.error, 'buttons': len(api.buttons), 'hooks': len(api.hooks)}
                      for pid, api in _loaded.items()}
            (root / 'status.json').write_text(json.dumps(status, indent=1), encoding='utf-8')
    except OSError:
        pass


def _busy():
    from . import _job as map_job, animations_ui, cosmetics_ui, effects_ui, npcs_ui, props_ui
    scene = bpy.context.scene
    return {'maps': (scene.frostbite.status, bool(map_job)),
            'cosmetics': (scene.frostbite_cosmetics.status, bool(cosmetics_ui._job)),
            'npcs': (scene.frostbite_npcs.status, bool(npcs_ui._job)),
            'props': (scene.frostbite_props.status, bool(props_ui._job)),
            'effects': (scene.frostbite_effects.status, bool(effects_ui._job)),
            'animations': (scene.frostbite_animations.status, bool(animations_ui._job))}


def _watch_imports():
    if bpy.context.scene is None:
        return
    for kind, (status, busy) in _busy().items():
        if busy and kind not in _tabs:
            _tabs[kind] = {o.name for o in bpy.data.objects}
        elif not busy and kind in _tabs:
            before = _tabs.pop(kind)
            if status.startswith('Done') and _loaded:
                added = [o for o in bpy.data.objects if o.name not in before]
                event = ImportEvent(kind, status, added)
                for api in list(_loaded.values()):
                    for hook in api.hooks:
                        try:
                            hook(event)
                        except Exception:
                            api.fail('after import')


def tick():
    try:
        stamp = _stamp_now()
        if stamp != _stamp[0]:
            _stamp[0] = stamp
            load()
        _watch_imports()
    except Exception:
        traceback.print_exc()
    return 0.5


class FROSTBITE_OT_plugin_button(bpy.types.Operator):
    bl_idname = 'frostbite.plugin_button'
    bl_label = 'Plugin button'
    bl_options = {'REGISTER', 'UNDO'}
    plugin: bpy.props.StringProperty()
    index: bpy.props.IntProperty()

    @classmethod
    def description(cls, context, properties):
        api = _loaded.get(properties.plugin)
        if api and 0 <= properties.index < len(api.buttons):
            return api.buttons[properties.index]['description'] or api.buttons[properties.index]['label']
        return 'Plugin button'

    def execute(self, context):
        api = _loaded.get(self.plugin)
        if not api or not 0 <= self.index < len(api.buttons):
            return {'CANCELLED'}
        try:
            api.buttons[self.index]['fn'](context)
        except Exception:
            api.fail(api.buttons[self.index]['label'])
            self.report({'ERROR'}, api.error)
            return {'CANCELLED'}
        return {'FINISHED'}


class FROSTBITE_OT_open_plugins(bpy.types.Operator):
    bl_idname = 'frostbite.open_plugins'
    bl_label = 'Open plugins folder'
    bl_description = 'Open the folder FrostyBlender loads plugins from'

    def execute(self, context):
        folder().mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.path_open(filepath=str(folder()))
        return {'FINISHED'}


class FROSTBITE_PT_plugins(bpy.types.Panel):
    bl_label = 'Plugins'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Plugins'

    def draw(self, context):
        layout = self.layout
        if not _loaded:
            layout.label(text='No plugins on. Add them in the app.', icon='PLUGIN')
        for pid, api in _loaded.items():
            box = layout.box()
            box.label(text='%s %s' % (api.name, api.manifest.get('version', '')), icon='PLUGIN')
            if api.error:
                box.label(text=api.error[:90], icon='ERROR')
            for index, button in enumerate(api.buttons):
                op = box.operator('frostbite.plugin_button', text=button['label'],
                                  icon=button['icon'] if button['icon'] in _ICONS else 'PLUGIN')
                op.plugin, op.index = pid, index
            for line in api.lines:
                box.label(text=line[:90])
        layout.operator('frostbite.open_plugins', icon='FILEBROWSER')


_ICONS = set(bpy.types.UILayout.bl_rna.functions['prop'].parameters['icon'].enum_items.keys())
classes = (FROSTBITE_OT_plugin_button, FROSTBITE_OT_open_plugins, FROSTBITE_PT_plugins)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    _stamp[0] = None
    bpy.app.timers.register(tick, first_interval=1.0, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    unload()
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
