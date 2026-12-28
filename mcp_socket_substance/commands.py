# Shared by the standalone stdio client and the Painter plugin.
TEXT = {"type": "string", "minLength": 1}
NUMBER = {"type": "number", "minimum": 0, "maximum": 1}
TARGET = {"texture_set": TEXT, "stack": TEXT}
LAYER = {"uid": TEXT}
CHANNELS = {"type": "object", "minProperties": 1, "additionalProperties": {"oneOf": [
    NUMBER, {"type": "array", "items": NUMBER, "minItems": 3, "maxItems": 3}]}}
PARAMS = {"type": "object", "minProperties": 1}
RESOURCE = {"resource": TEXT, "shelf": TEXT}
TOOLS = {
    "create_fill_layer": ("Insert a new top fill. Map channel names to scalar or sRGB triple [0,1]. "
                          "Use get_scene_info to check channel names.",
                          dict(TARGET, name=TEXT, parent_uid=TEXT, channels=CHANNELS, opacity=NUMBER), ["name", "channels"]),
    "add_generator": ("Add a black mask and generator by exact SUBSTANCE ID, e.g. mg_dirt/mg_dirt. "
                      "Use append=true to add a generator to an existing mask.",
                      dict(TARGET, **LAYER, **RESOURCE, parameters=PARAMS, append={"type":"boolean"}), ["uid", "resource"]),
    "set_layer_parameters": ("Edit layer by uid. Use color_label alone for a visible unique row. Opacity affects all active channels. Channels replace "
                             "existing fill sources. Parameters edit one mask generator.",
                             dict(TARGET, **LAYER, name=TEXT, color_label={"type":"string","enum":["none","red","orange","yellow","green","teal","blue","purple"]}, visible={"type": "boolean"}, opacity=NUMBER,
                                  channels=CHANNELS, generator_uid=TEXT, parameters=PARAMS), ["uid"]),
    "apply_smart_material": ("Insert a SMART_MATERIAL from search_resources by exact resource and shelf.",
                             dict(TARGET, **RESOURCE, name=TEXT, parent_uid=TEXT), ["resource"]),
    "compare_before_after": ("Call before, edit, then call after without moving the camera. "
                             "Returns a side-by-side viewport PNG path. No layer toggles.",
                             {"action": dict(TEXT, enum=["before", "after"])}, ["action"]),
    "export_textures": ("Preview one stack as 8-bit PNG into a new absolute directory. "
                        "Use execute=true only after approval. May block the UI.",
                        dict(TARGET, directory=TEXT, preset=TEXT, execute={"type": "boolean"},
                             size={"type": "integer", "enum": [128,256,512,1024,2048,4096,8192]}),
                        ["directory", "preset"]),
    "bake_mesh_maps": ("Preview current bake settings per texture set. Start replaces enabled maps. "
                       "Confirm exact names in confirm_maps. Poll status for completion.",
                       dict(TARGET, action=dict(TEXT, enum=["preview", "start", "status"]),
                            confirm_maps={"type": "array", "items": TEXT}), []),
}


EFFECT = dict(TARGET, **LAYER, effect_uid=TEXT, channel=TEXT)
SIDE = dict(TEXT, enum=["above", "below"])
CONTEXT = dict(TEXT, enum=["content", "mask"])
TOOLS.update({
    "set_blending_mode": ("Set a channel blend by exact mode from get_scene_info.blending_modes. "
                          "For mask effects pass parent uid and effect_uid, omit channel.",
                          dict(EFFECT, mode=TEXT), ["uid", "mode"]),
    "set_channel_opacity": ("Set one channel opacity in [0,1]. For mask effects pass the parent uid "
                            "and effect_uid without channel.",
                            dict(EFFECT, opacity=NUMBER), ["uid", "opacity"]),
    "set_active_channels": ("Replace enabled fill channels with a nonempty list of channel names. "
                            "Omitted channels are disabled. Sources are not restored by this tool.",
                            dict(TARGET, **LAYER, channels={"type":"array", "items":TEXT,
                                 "minItems":1, "uniqueItems":True}), ["uid","channels"]),
    "move_layer": ("Windows, foreground Painter, visible uniquely named siblings only. "
                   "Moves the physical mouse. Explicit user permission required for allow_mouse=true. "
                   "Do not touch the mouse during drag. Inspect order after any error.",
                   dict(TARGET, **LAYER, target_uid=TEXT, side=SIDE, allow_mouse={"type":"boolean"}),
                   ["uid", "target_uid", "side", "allow_mouse"]),
    "duplicate_layer": ("Duplicate via the native Layers panel action in the active stack. "
                        "Requires a visible Layers panel. Optional unique new name.",
                        dict(TARGET, **LAYER, name=TEXT), ["uid"]),
    "create_group": ("Create a named empty top group, optionally inside parent_uid. Alternatively "
                     "wrap contiguous siblings using layer_uids in the active Layers panel.",
                     dict(TARGET, name=TEXT, parent_uid=TEXT, layer_uids={"type":"array",
                          "items":TEXT, "minItems":1, "uniqueItems":True}), ["name"]),
    "add_filter": ("Insert a FILTER resource by exact ID into content or an existing mask. "
                   "For example blur/blur. Optional parameters.",
                   dict(TARGET, **LAYER, **RESOURCE, context=CONTEXT, parameters=PARAMS),
                   ["uid", "resource", "context"]),
    "add_anchor_point": ("Insert a named reference into layer content or an existing mask.",
                         dict(TARGET, **LAYER, context=CONTEXT, name=TEXT), ["uid", "context"]),
})

# Extended tool catalogue. Imported by Painter and loaded with runpy by stdio.
BOOL = {"type":"boolean"}
FLOAT = {"type":"number"}
INT = {"type":"integer"}
OBJ = {"type":"object"}
STRINGS = {"type":"array", "items":TEXT}
VECTOR = {"type":"array", "items":FLOAT}
LIMIT = {"type":"integer", "minimum":1, "maximum":200}
ITEM = dict(TARGET, uid=TEXT)
FX = dict(ITEM, effect_uid=TEXT)
OPT = dict(FX, channel=TEXT)
RES = dict(resource=TEXT, shelf=TEXT)
EXTENDED = {}
SAFE = {"compare_before_after"}


def choices(values):
    return dict(TEXT, enum=values.split())


def tool(name, doc, fields, required="", safe=False):
    EXTENDED[name] = (doc, fields, required.split())
    if safe:
        SAFE.add(name)


tool("bridge_capabilities", "Installed APIs, supported actions, restrictions and tool groups.", {}, safe=True)
tool("query_layers","Filter by name substring, type, mask or visibility. Optional fields, pagination.",
     dict(TARGET, query=TEXT, node_type=TEXT, masked=BOOL, visible=BOOL, fields=STRINGS, offset=INT, limit=LIMIT), safe=True)
tool("inspect_effect","One effect including source, settings and optional parameter keys.",
     dict(OPT, keys=STRINGS),"uid effect_uid",True)
tool("audit_project","Heuristic checks on project maps, channels, layers, dependencies and cost.",
     dict(limit=LIMIT, threshold=INT, texture_set=TEXT),safe=True)
tool("anchor_dependencies","Anchor points and direct references, including unresolved inputs.",
     dict(TARGET, limit=LIMIT),safe=True)
tool("get_view_state","Camera pose, display modes, environment, rotation and exposure.", {},safe=True)
tool("preview_resources","Contact sheet for matching items in the current Assets list. Indices start at zero.",
     dict(query=TEXT, offset=INT, limit=LIMIT),safe=True)
tool("list_recipes","List local JSON recipes, optional full specification by recipe ID.",dict(recipe=TEXT),safe=True)
tool("diff_checkpoint","Compare a named in-memory checkpoint to the current stack.",dict(TARGET,name=TEXT,limit=LIMIT),"name",True)
tool("inspect_projection","Inspect a fill layer or fill effect and supported projection settings.",FX,"uid",True)
tool("get_geometry","Read mesh names, UV tiles and enabled geometry for a layer.",ITEM,"uid",True)
tool("edit_mask","Create black/white mask, enable, disable or invert using a new Levels effect. No mask deletion.",
     dict(ITEM,action=choices("black white enable disable invert")),"uid action")
tool("add_effect","Insert fill, levels, paint, compare or smart_mask. Default mask. Supply exact resource and shelf for a smart mask or procedural.",
     dict(ITEM, kind=choices("fill levels paint compare smart_mask"),context=CONTEXT,channel=TEXT,
          **RES, value=CHANNELS["additionalProperties"],parameters=OBJ),"uid kind")
tool("edit_effect","Edit effect name, visibility or parameters. Use inspect_effect first. Optional channel for fill.",
     dict(OPT,name=TEXT,visible=BOOL,parameters=OBJ),"uid effect_uid")
tool("move_effect","Move one effect via native Layers actions on the active stack.",
     dict(FX,direction=choices("top up down bottom")),"uid effect_uid direction")
tool("link_anchor_point","Connect an earlier anchor to a fill layer or effect. Omit channel for mask. Optional generator input.",
     dict(OPT,anchor_uid=TEXT,input=TEXT),"uid anchor_uid")
tool("set_projection","Update fill UV scale/offset (pairs), rotation in degrees, wrapping and 3D transforms (triples).",
     dict(FX,mode=choices("UV Triplanar Planar Spherical Cylindrical"),scale=VECTOR,offset=VECTOR,
          rotation=FLOAT,scale_3d=VECTOR,offset_3d=VECTOR,rotation_3d=VECTOR,wrap=TEXT),"uid")
tool("set_geometry_mask","Include listed meshes or UV tiles (UDIM numbers). Use get_geometry first.",
     dict(ITEM,meshes=STRINGS,tiles={"type":"array","items":INT}),"uid")
tool("set_channel_source","Assign resource, uniform color or update existing SBSAR parameters. Omit channel for mask.",
     dict(OPT,**RES,value=CHANNELS["additionalProperties"],parameters=OBJ,material=BOOL),"uid")
tool("resource_io","Import into project/session by usage or export a group/mask to a NEW directory. Preview unless execute=true.",
     dict(ITEM,action=choices("import_session import_project export_material export_mask"),
          path=TEXT,name=TEXT,usage=TEXT,execute=BOOL),"action path")
tool("transfer_layer","Create a linked instance or copy a group via smart material in another texture set. Preview unless execute=true.",
     dict(ITEM,destination=TEXT,destination_stack=TEXT,action=choices("instance copy_group"),execute=BOOL),"uid destination action")
tool("batch_edit","Preview or execute up to 50 actions, stopping on failure. Steps are {tool,arguments}. Optional uids expand a template. See bridge_capabilities.",
     dict(TARGET,steps={"type":"array","items":OBJ},uids=STRINGS,execute=BOOL),"steps")
tool("checkpoint","Create, list, export or restore named checkpoints of supported layer settings. Restore previews unless execute=true.",
     dict(TARGET,action=choices("create list export restore"),name=TEXT,uids=STRINGS,execute=BOOL),"action")
tool("edit_session","Start a named MCP Edits group, inspect, hide or show by name in this stack. Use returned parent_uid for new layers.",
     dict(TARGET,action=choices("start list hide show"),name=TEXT),"action")
tool("apply_recipe","Build an editable recipe group. Preview unless execute=true. Optional parent_uid from edit_session.",
     dict(TARGET,recipe=TEXT,name=TEXT,parent_uid=TEXT,seed=INT,intensity=NUMBER,scale=FLOAT,
          color=VECTOR,visible=BOOL,execute=BOOL),"recipe")
tool("set_camera","Set camera position, Euler XYZ degrees, field of view, relative zoom, or orbit around explicit pivot.",
     dict(position=VECTOR,rotation=VECTOR,fov=FLOAT,zoom=FLOAT,pivot=VECTOR,orbit=FLOAT))
tool("set_lighting","Environment resource, exposure EV or rotation in degrees. Check get_view_state.",
     dict(RES,exposure=FLOAT,rotation=FLOAT))
tool("set_view_mode","Display Material, Mask (supply uid), a channel or mesh map using the exact label or index from get_view_state.",
     dict(ITEM,mode=TEXT,index=INT))
tool("capture_views","Capture 1-8 camera poses, view modes or lighting variants. Each item accepts camera, view, lighting and label. Restore view afterwards.",
     dict(views={"type":"array","items":OBJ},wait_ms=INT),"views")
tool("compare_variants","Capture mutually exclusive layer or group variants and restore visibility. Use siblings.",
     dict(TARGET,uids=STRINGS,wait_ms=INT),"uids")
TOOLS.update(EXTENDED)
