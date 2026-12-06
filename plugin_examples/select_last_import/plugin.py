"""Example FrostyBlender plugin: remembers what the last import added and selects it on request."""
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
        fb.log('Selected %d objects' % len(last))

    fb.add_button('Select last import', select, 'Select every object the last import added', icon='RESTRICT_SELECT_OFF')
