# Making a FrostyBlender plugin

A plugin is a small piece of Python that FrostyBlender loads inside Blender. It can run its own step after every
import (from the app or a sidebar tab) and add its own buttons to the **Plugins** tab in Blender's sidebar (N panel).

Players install plugins from the app: **Plugins → Install from .zip…**, then switch them on.

## Files

A plugin is a folder with two files, zipped up to share:

```
my_plugin/
  plugin.json
  plugin.py
```

`plugin.json`:

```json
{
  "name": "Select last import",
  "version": "1.0.0",
  "author": "you",
  "description": "One line about what it does.",
  "api": 1
}
```

`plugin.py` needs a `register(fb)` function. `unregister()` is optional, for cleaning up anything you added to
Blender yourself.

```python
import bpy

last = []


def register(fb):
    @fb.on_import
    def remember(event):
        last[:] = [o.name for o in event.objects]
        fb.log('%s import added %d objects' % (event.kind, len(last)))

    def select(context):
        for o in context.view_layer.objects:
            o.select_set(o.name in last)

    fb.add_button('Select last import', select, 'Select every object the last import added')
```

The full example is in [plugin_examples/select_last_import](plugin_examples/select_last_import).

## What `fb` gives you

| | |
|---|---|
| `fb.on_import(fn)` | `fn(event)` runs after each finished import. `event.kind` is `maps`, `cosmetics`, `npcs`, `props`, `effects` or `animations`; `event.status` is the tab's "Done: …" line; `event.objects` lists the Blender objects it added. |
| `fb.add_button(label, fn, description='', icon='PLUGIN')` | A button in the Plugins tab. `fn(context)` runs when it's clicked (one undo step). `icon` is any Blender icon name. |
| `fb.log(text)` | A line under your plugin in the Plugins tab (the last 5 are kept) and in Blender's console. |
| `fb.folder` | Your plugin's folder (a `pathlib.Path`), for data files you ship with it. |
| `fb.id`, `fb.name`, `fb.manifest` | The folder name, the display name and `plugin.json` as a dict. |

You can use all of `bpy`. Imports of other files in your folder work with
`importlib` or by adding `fb.folder` to `sys.path` yourself.

## Testing while you write it

Put your folder in `%LOCALAPPDATA%\FrostyBlender\plugins\` (the app's **Open plugins folder** button) and switch it on
in the app. Blender reloads every plugin within a second whenever `plugin.py`, `plugin.json` or the on/off list
changes, so save and try again. If your plugin fails, the error shows in the Plugins tab and the app, and the full
traceback is in Blender's console (Window → Toggle System Console).

## Rules

- The folder name (from the zip's top folder, or the zip's file name) must be lowercase letters, digits, `_` or `-`.
- Plugins run with full access, like any Blender add-on. Say clearly what yours does, and don't ship anything
  you didn't write or don't have the rights to.
