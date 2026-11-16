"""Blender materials matching Aura's frostbite_pbr shader.

Every material uses the same node layout around one shared node group, so
EEVEE compiles a single shader for the whole map instead of one per material.
"""
import bpy


def placeholder(name, rgba):
    img = bpy.data.images.get(name)
    if img is None:
        # 4x4 rather than 1x1: Blender 5.2 crashes building mipmaps for 1x1 images.
        # generated_color (not edited pixels) is what survives saving the .blend.
        img = bpy.data.images.new(name, 4, 4, alpha=True)
        img.generated_color = rgba
        img.colorspace_settings.name = 'Non-Color'
    return img


def surface_group():
    group = bpy.data.node_groups.get('Frostbite Surface')
    if group:
        return group
    group = bpy.data.node_groups.new('Frostbite Surface', 'ShaderNodeTree')
    for name, kind, default in [
            ('Base Color', 'NodeSocketColor', (1, 1, 1, 1)), ('Base Alpha', 'NodeSocketFloat', 1),
            ('Normal Color', 'NodeSocketColor', (.5, .5, 1, 1)), ('Normal Alpha', 'NodeSocketFloat', .5),
            ('Tint', 'NodeSocketColor', (1, 1, 1, 1)), ('Roughness', 'NodeSocketFloat', .7),
            ('Metallic', 'NodeSocketFloat', 0), ('Alpha Cutoff', 'NodeSocketFloat', -1),
            ('Normal Strength', 'NodeSocketFloat', 1), ('Normal X From Alpha', 'NodeSocketFloat', 0)]:
        group.interface.new_socket(name, in_out='INPUT', socket_type=kind).default_value = default
    group.interface.new_socket('BSDF', in_out='OUTPUT', socket_type='NodeSocketShader')
    n, link = group.nodes, group.links.new
    gi, go = n.new('NodeGroupInput'), n.new('NodeGroupOutput')

    def math(op, a=None, b=None, c=None, clamp=False):
        node = n.new('ShaderNodeMath')
        node.operation = op
        node.use_clamp = clamp
        for i, value in enumerate((a, b, c)):
            if isinstance(value, bpy.types.NodeSocket):
                link(value, node.inputs[i])
            elif value is not None:
                node.inputs[i].default_value = value
        return node.outputs[0]

    tint = n.new('ShaderNodeMix')
    tint.data_type, tint.blend_type = 'RGBA', 'MULTIPLY'
    tint.inputs['Factor'].default_value = 1
    link(gi.outputs['Base Color'], tint.inputs['A'])
    link(gi.outputs['Tint'], tint.inputs['B'])
    alpha = math('GREATER_THAN', gi.outputs['Base Alpha'], gi.outputs['Alpha Cutoff'])

    # Two-channel normal: X from R (or A for _ny maps), Y from G negated because
    # Blender's V points up, Z rebuilt as sqrt(1 - x^2 - y^2) like Aura's shader.
    rgb = n.new('ShaderNodeSeparateColor')
    link(gi.outputs['Normal Color'], rgb.inputs['Color'])
    pick = n.new('ShaderNodeMix')
    pick.data_type = 'FLOAT'
    link(gi.outputs['Normal X From Alpha'], pick.inputs['Factor'])
    link(rgb.outputs['Red'], pick.inputs['A'])
    link(gi.outputs['Normal Alpha'], pick.inputs['B'])
    x = math('MULTIPLY_ADD', pick.outputs['Result'], 2.0, -1.0)
    y = math('MULTIPLY_ADD', rgb.outputs['Green'], -2.0, 1.0)
    z = math('SQRT', math('SUBTRACT', 1.0, math('MULTIPLY_ADD', y, y, math('MULTIPLY', x, x)), clamp=True))
    vec = n.new('ShaderNodeCombineXYZ')
    link(x, vec.inputs['X'])
    link(y, vec.inputs['Y'])
    link(z, vec.inputs['Z'])
    pack = n.new('ShaderNodeVectorMath')
    pack.operation = 'MULTIPLY_ADD'
    pack.inputs[1].default_value = pack.inputs[2].default_value = (.5, .5, .5)
    link(vec.outputs[0], pack.inputs[0])
    nmap = n.new('ShaderNodeNormalMap')
    link(gi.outputs['Normal Strength'], nmap.inputs['Strength'])
    link(pack.outputs[0], nmap.inputs['Color'])

    bsdf = n.new('ShaderNodeBsdfPrincipled')
    link(tint.outputs['Result'], bsdf.inputs['Base Color'])
    link(alpha, bsdf.inputs['Alpha'])
    link(gi.outputs['Roughness'], bsdf.inputs['Roughness'])
    link(gi.outputs['Metallic'], bsdf.inputs['Metallic'])
    link(nmap.outputs['Normal'], bsdf.inputs['Normal'])
    link(bsdf.outputs['BSDF'], go.inputs['BSDF'])
    for i, node in enumerate(n):
        node.location = (i * 160 - 1400, (i % 4) * -180)
    return group


def build_material(mat, doc, image, game_shaders=False):
    _build_material(mat, doc, image, game_shaders)
    if 'meshscatter' in doc.get('shader_name', '').lower() and mat.node_tree:
        _terrain_tint(mat, doc)


def _terrain_tint(mat, doc):
    """Terrain scatter (grass, leaves) takes on the colour of the terrain under it, as the game's mesh scatter
    shaders do by Terrain_Color_Blend. The colour comes from the terrain scatter modifier's instances
    (terrain_scatter.py); anything else using the material keeps its own colour."""
    tree = mat.node_tree
    base = tree.nodes.active
    if base is None or base.type != 'TEX_IMAGE':
        return
    targets = [link.to_socket for link in tree.links if link.from_socket == base.outputs['Color']]
    if not targets:
        return
    blend = (doc.get('vectors') or {}).get('Terrain_Color_Blend', [.5])[0]
    x, y = base.location
    colour = tree.nodes.new('ShaderNodeAttribute')
    colour.attribute_type, colour.attribute_name = 'INSTANCER', 'terrain_colour'
    colour.location = (x, y + 260)
    marked = tree.nodes.new('ShaderNodeAttribute')
    marked.attribute_type, marked.attribute_name = 'INSTANCER', 'terrain_scatter'
    marked.location = (x, y + 480)
    amount = tree.nodes.new('ShaderNodeMath')
    amount.operation = 'MULTIPLY'
    amount.inputs[1].default_value = float(blend)
    amount.location = (x + 200, y + 400)
    tree.links.new(marked.outputs['Fac'], amount.inputs[0])
    mix = tree.nodes.new('ShaderNodeMix')
    mix.data_type, mix.label = 'RGBA', 'Terrain colour'
    mix.location = (x + 380, y + 200)
    tree.links.new(amount.outputs[0], mix.inputs['Factor'])
    tree.links.new(base.outputs['Color'], mix.inputs['A'])
    tree.links.new(colour.outputs['Color'], mix.inputs['B'])
    for socket in targets:
        tree.links.new(mix.outputs['Result'], socket)


def _mixer(mat):
    """node(kind, x, y, **settings) and mix(a, b, factor, x, y, label) for colour mixes; values or sockets."""
    nodes, link = mat.node_tree.nodes, mat.node_tree.links.new

    def node(kind, x, y, **settings):
        n = nodes.new(kind)
        n.location = (x, y)
        for key, value in settings.items():
            setattr(n, key, value)
        return n

    def mix(a, b, factor, x, y, label=''):
        m = node('ShaderNodeMix', x, y, data_type='RGBA', label=label)
        for socket, value in (('A', a), ('B', b), ('Factor', factor)):
            if isinstance(value, bpy.types.NodeSocket):
                link(value, m.inputs[socket])
            else:
                m.inputs[socket].default_value = value
        return m.outputs['Result']
    return node, mix


def quadrant_colour(mat, quadrants, uvmap, x, y):
    """Of four colours Q1..Q4, the one for the UV quadrant a point lies in (u <= 0, Frostbite v <= 1): a socket,
    or the colour itself when all four agree. Battle for Neighborville prop tints and decal colours use it."""
    node, mix = _mixer(mat)
    link = mat.node_tree.links.new
    q1, q2, q3, q4 = (tuple(c) for c in quadrants)
    if len({q1, q2, q3, q4}) == 1:
        return q1
    uv = node('ShaderNodeSeparateXYZ', x, y)
    link(uvmap.outputs['UV'], uv.inputs[0])
    left = node('ShaderNodeMath', x + 150, y + 70, operation='LESS_THAN')
    link(uv.outputs['X'], left.inputs[0])
    left.inputs[1].default_value = 1e-5                      # u <= 0
    top = node('ShaderNodeMath', x + 150, y - 70, operation='GREATER_THAN')
    link(uv.outputs['Y'], top.inputs[0])
    top.inputs[1].default_value = -1e-5                      # Frostbite v <= 1 (Blender's V is flipped)
    return mix(mix(q3, q4, left.outputs[0], x + 300, y - 150), mix(q1, q2, left.outputs[0], x + 300, y + 50),
               top.outputs[0], x + 450, y - 30, 'Colour by UV quadrant')


def _prop_tint(mat, colours, uvmap, normal, target):
    """Battle for Neighborville prop tints (tools/convert_legacy.py bfn_tint): the colour of the UV quadrant
    (u <= 0, Frostbite v <= 1: Q1..Q4) where the normal texture's alpha is white, Tint_Color2 where it is black."""
    link = mat.node_tree.links.new
    _, mix = _mixer(mat)
    q1 = tuple(colours['quadrants'][0])
    colour = quadrant_colour(mat, colours['quadrants'], uvmap, -700, 450)
    if colours.get('masked') and normal is not None:
        colour = mix(tuple(colours.get('unmasked', (1, 1, 1, 1))), colour, normal.outputs['Alpha'], -100, 300,
                     'Tint mask (normal alpha)')
    if isinstance(colour, bpy.types.NodeSocket):
        link(colour, target)
    else:
        target.default_value = colour
    # Solid view shows the main tint.
    mat.diffuse_color = q1


EMISSION_NODE = 'Game emission'


def _emission(mat, emissive, uvmap, mask, tile, group, out):
    """Battle for Neighborville prop glow (tools/convert_legacy.py bfn_emissive): the mask texture's alpha times
    the colour of the UV quadrant, added to the surface. The colours are luminance in nits; the importer sets the
    strength once it knows the map's sun (scene_import.Importer.scale_emission)."""
    link = mat.node_tree.links.new
    node, mix = _mixer(mat)
    link(tile.outputs['Vector'], mask.inputs['Vector'])
    mask.label = 'Mask (alpha: glow)'
    peak = max(max(q) for q in emissive['quadrants']) or 1.0
    colour = quadrant_colour(mat, [[v / peak for v in q] + [1.0] for q in emissive['quadrants']], uvmap, -700, -700)
    glow = mix((0, 0, 0, 1), colour, mask.outputs['Alpha'], -100, -550, 'Glow mask (mask alpha)')
    emission = node('ShaderNodeEmission', 100, -450, name=EMISSION_NODE, label='Game emission')
    link(glow, emission.inputs['Color'])
    emission.inputs['Strength'].default_value = 0.0
    add = node('ShaderNodeAddShader', 300, -100)
    link(group.outputs['BSDF'], add.inputs[0])
    link(emission.outputs['Emission'], add.inputs[1])
    out.location = (500, 0)
    link(add.outputs['Shader'], out.inputs['Surface'])
    mat['frostbite_emissive_nits'] = peak


def _build_material(mat, doc, image, game_shaders=False):
    if doc.get('surface') == 'water':
        from .water_materials import build
        build(mat, doc, image)
        return
    if doc.get('surface') == 'terrain':
        from .terrain_materials import build
        build(mat, doc, image)
        return
    if doc.get('surface') == 'decal':
        from .decal_materials import build
        build(mat, doc, image)
        return
    if doc.get('surface') == 'prop_decal':
        from .decal_materials import build_prop
        build_prop(mat, doc, image)
        return
    if doc.get('profile') == 'gw1' or doc.get('shader_name', '').lower().startswith('_pvz/shaders/'):
        from .gw1_materials import build
        build(mat, doc, image)
        return
    if doc.get('profile') == 'gw2':
        from .gw2_materials import build
        build(mat, doc, image)
        return
    if game_shaders:
        from .game_materials import build as build_game
        if build_game(mat, doc, image):
            return
    params = doc.get('parameters') or [[1, 1, 1, 1], [.7, 0, 1, 0], [1, 1, 0, 0], [0, 0, 0, 0]]
    # `tint` and parameters[0] describe the same colour in GW exports.
    tint = doc.get('tint') or params[0]
    surface, tiling = params[1], params[2]
    textures = doc.get('textures', {})
    cutoff = doc.get('alpha_cutoff', -1)
    cutoff = -1.0 if cutoff is None or cutoff < 0 else float(cutoff)
    mat.use_nodes = True
    mat.use_backface_culling = not doc.get('double_sided', False)
    mat.diffuse_color = (tint[0], tint[1], tint[2], 1)
    nodes, link = mat.node_tree.nodes, mat.node_tree.links.new
    nodes.clear()

    uvmap = nodes.new('ShaderNodeUVMap')
    uvmap.location = (-900, 0)
    # Aura applies uv*scale+offset with V down; this is the same transform with V up.
    tile = nodes.new('ShaderNodeVectorMath')
    tile.operation = 'MULTIPLY_ADD'
    tile.location = (-700, 0)
    tile.inputs[1].default_value = (tiling[0], tiling[1], 1)
    tile.inputs[2].default_value = (tiling[2], 1 - tiling[1] - tiling[3], 0)
    link(uvmap.outputs['UV'], tile.inputs[0])

    base = nodes.new('ShaderNodeTexImage')
    base.label = 'Base Color'
    base.image = image(textures.get('base'), False) or placeholder('frostbite_white', (1, 1, 1, 1))
    base.location = (-450, 200)
    normal_image = image(textures.get('normal'), True) if float(surface[2]) > .5 else None
    normal = nodes.new('ShaderNodeTexImage')
    normal.image = normal_image or placeholder('frostbite_flat_normal', (.5, .5, 1, .5))
    normal.location = (-450, -150)
    for tex in (base, normal):
        link(tile.outputs['Vector'], tex.inputs['Vector'])

    group = nodes.new('ShaderNodeGroup')
    group.node_tree = surface_group()
    group.location = (-100, 0)
    gin = group.inputs
    link(base.outputs['Color'], gin['Base Color'])
    link(base.outputs['Alpha'], gin['Base Alpha'])
    link(normal.outputs['Color'], gin['Normal Color'])
    link(normal.outputs['Alpha'], gin['Normal Alpha'])
    gin['Tint'].default_value = (tint[0], tint[1], tint[2], 1)
    if doc.get('tint_colours'):
        _prop_tint(mat, doc['tint_colours'], uvmap, normal if normal_image else None, gin['Tint'])
    gin['Roughness'].default_value = float(surface[0])
    gin['Metallic'].default_value = float(surface[1])
    gin['Alpha Cutoff'].default_value = cutoff
    gin['Normal Strength'].default_value = 1.0 if normal_image else 0.0
    gin['Normal X From Alpha'].default_value = 1.0 if float(surface[3]) > .5 else 0.0

    out = nodes.new('ShaderNodeOutputMaterial')
    out.location = (150, 0)
    link(group.outputs['BSDF'], out.inputs['Surface'])
    if textures.get('mask'):
        mask = nodes.new('ShaderNodeTexImage')
        mask.image = image(textures['mask'], True)
        mask.label = 'Mask (unused by Aura shader)'
        mask.location = (-450, -500)
        if doc.get('emissive'):
            _emission(mat, doc['emissive'], uvmap, mask, tile, group, out)
    # Solid/Texture view uses the active image, independently of BSDF links.
    for node in nodes:
        node.select = False
    base.select = True
    nodes.active = base
