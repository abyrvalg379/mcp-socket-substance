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
                          dict(TARGET, name=TEXT, channels=CHANNELS, opacity=NUMBER), ["name", "channels"]),
    "add_generator": ("Add a black mask and generator by exact SUBSTANCE ID, e.g. mg_dirt/mg_dirt. "
                      "Use append=true to add a generator to an existing mask.",
                      dict(TARGET, **LAYER, **RESOURCE, parameters=PARAMS, append={"type":"boolean"}), ["uid", "resource"]),
    "set_layer_parameters": ("Edit layer by uid. Opacity affects all active channels. Channels replace "
                             "existing fill sources. Parameters edit one mask generator.",
                             dict(TARGET, **LAYER, name=TEXT, visible={"type": "boolean"}, opacity=NUMBER,
                                  channels=CHANNELS, generator_uid=TEXT, parameters=PARAMS), ["uid"]),
    "apply_smart_material": ("Insert a SMART_MATERIAL from search_resources by exact resource and shelf.",
                             dict(TARGET, **RESOURCE, name=TEXT), ["resource"]),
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
    "move_layer": ("Windows 100% scaling, foreground Painter, visible uniquely named siblings only. "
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
