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
    req = list(required) if isinstance(required, (list, tuple)) else required.split()
    EXTENDED[name] = (doc, fields, req)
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
     dict(TARGET,steps={"type":"array","items":OBJ},uids=STRINGS,checkpoint=TEXT,continue_on_error=BOOL,execute=BOOL),"steps")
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
# v0.7.0 advanced tools (30). Added to EXTENDED/TOOLS through tool().
DETAIL = choices("summary normal full")
MASK_TARGET = dict(TARGET, uid=TEXT)
MASK_STEPS = {"type": "array", "items": OBJ}
tool("build_procedural_mask", "Plan or build a procedural mask from a named preset (AO dirt, curvature edge wear, position gradient, world-space normal directions, thickness, top/bottom accumulation, horizontal dust, directional streaks, exposed edges, cavity dirt, fresh/old damage) or an explicit effect chain. Parameters: intensity, contrast, balance, scale, seed, invert, blur, direction, height_range, edge_width, edge_softness, grunge_amount, noise_scale, opacity. Preview by default; execute=true requires target layer uid.",
     dict(MASK_TARGET, preset=TEXT, parameters=OBJ, steps=MASK_STEPS, execute=BOOL), [], False)
tool("inspect_mask_stack", "Inspect mask effects of a layer with source resources, parameters and UIDs. detail=summary|normal|full.",
     dict(MASK_TARGET, detail=DETAIL, limit=LIMIT, offset=INT), "uid", True)
tool("copy_mask_stack", "Reconstruct supported mask effect chain from source_uid onto target_uid. Not a pixel-exact copy. Preview by default; Choose an unmasked target. Existing masks are protected.",
     dict(MASK_TARGET, source_uid=TEXT, replace=BOOL, execute=BOOL), "uid source_uid")
tool("combine_masks", "Append supported mask effects from source_uid onto target uid using a Painter blend mode (Multiply, Add, Subtract, Max, Min, Overlay, Screen, Normal). Preview by default; reconstructed, not exact copy.",
     dict(MASK_TARGET, source_uid=TEXT, mode=choices("Multiply Add Subtract Max Min Overlay Screen Normal"), execute=BOOL), "uid source_uid")
tool("build_effect_chain", "Build a JSON effect chain on a layer mask or content. Steps support generator, fill, levels, compare, blur, histogram_scan, slope_blur, filter, anchor_point, smart_mask. Preview by default.",
     dict(ITEM, context=CONTEXT, steps=MASK_STEPS, execute=BOOL), "uid steps")
tool("validate_dependencies", "Detect cycles, gaps and duplicates in an effect-chain JSON (steps) or in live anchor-point dependencies. Read-only.",
     dict(TARGET, steps=MASK_STEPS, external_ids=STRINGS), [], True)
tool("list_materials", "List built-in declarative PBR material templates (10) with filter, pagination and detail=summary|normal|full.",
     dict(query=TEXT, category=TEXT, detail=DETAIL, limit=LIMIT, offset=INT), [], True)
tool("inspect_material_template", "Inspect one material template: global parameters, ranges, defaults, components, layers, required channels and mesh maps. detail=summary|normal|full.",
     dict(template=TEXT, detail=DETAIL), "template", True)
tool("build_material", "Plan or build an editable multi-layer material group from a template and global parameters (age, wear, dirt, dust, rust, humidity, oil, roughness, metalness, paint_color, primer_color, metal_color, scale, seed, intensity, quality). Supports components, disable_components, parent_uid. Preview by default; returns UIDs and partial report.",
     dict(TARGET, template=TEXT, name=TEXT, parameters=OBJ, components=STRINGS, disable_components=STRINGS, parent_uid=TEXT, execute=BOOL), "template")
tool("update_material", "Update an existing material group by uid or name. User-edited layers are protected and skipped unless overwrite_user_edits=true. Preview by default.",
     dict(TARGET, uid=TEXT, name=TEXT, template=TEXT, parameters=OBJ, components=STRINGS, disable_components=STRINGS, visible=BOOL, overwrite_user_edits=BOOL, execute=BOOL), [])
tool("create_material_variants", "Create independent A/B/C material variants or a parameter range series. Preview by default; execute=true builds separate groups. Supports named presets.",
     dict(TARGET, template=TEXT, name=TEXT, parameters=OBJ, variants=OBJ, parameter=TEXT, start=FLOAT, end=FLOAT, count=INT, preset=TEXT, components=STRINGS, disable_components=STRINGS, parent_uid=TEXT, continue_on_error=BOOL, execute=BOOL), "template")
tool("switch_material_variant", "Make one material variant group visible and hide the listed/prefix sibling variants. Returns changed visibility.",
     dict(TARGET, target=TEXT, names=STRINGS, prefix=TEXT, hide_others=BOOL), "target")
tool("export_material_json", "Export portable material JSON (template plan or supported live group structure) without UID dependence. Optional path; existing file is protected unless overwrite=true.",
     dict(TARGET, uid=TEXT, group=TEXT, template=TEXT, name=TEXT, parameters=OBJ, preset=TEXT, components=STRINGS, disable_components=STRINGS, path=TEXT, overwrite=BOOL, detail=DETAIL), [])
tool("import_material_json", "Validate and reconstruct a portable material JSON into the target stack/group. Does not transfer painted pixels; skipped/unsupported elements are reported. Preview by default.",
     dict(TARGET, document=OBJ, json=TEXT, path=TEXT, name=TEXT, parent_uid=TEXT, execute=BOOL), [])
tool("validate_material_json", "Validate material JSON schema, format version, parameters and unsafe fields without executing anything. Read-only.",
     dict(document=OBJ, json=TEXT, path=TEXT, material_id=TEXT), [], True)
tool("capture_turntable", "Capture a real Painter viewport turntable (1-36 angles, default 8) around a pivot, including optional top view, labels and contact sheet. Restores camera, display mode and selection via try/finally with per-property errors.",
     dict(TARGET, count=INT, start_deg=FLOAT, step_deg=FLOAT, elevation_deg=FLOAT, pivot=VECTOR, zoom=FLOAT, include_top=BOOL, labels_prefix=TEXT, wait_ms=INT, max_size=INT, sheet_width=INT), [])
tool("capture_channels", "Capture viewport display modes for Base Color, Roughness, Metallic, Normal, Height, AO, Opacity, Emissive or Mask where available. Contact sheet with labels; restores view/selection. Screenshots are display-referred, not linear PBR data.",
     dict(TARGET, channels=STRINGS, uid=TEXT, wait_ms=INT, max_size=INT, sheet_width=INT), [])
tool("capture_detail", "Macro viewport capture toward a pivot/zoom or FOV, optional normalized or pixel crop to a new PNG. Restores camera, display mode and selection.",
     dict(TARGET, pivot=VECTOR, zoom=FLOAT, fov=FLOAT, crop=OBJ, wait_ms=INT, max_size=INT), [])
tool("analyze_image", "Local image analysis with stdlib PNG decoder and optional lazy QImage: histogram, luminance, contrast, clipping, mean RGB, saturation, detail score, region crop, downsample and optional background exclusion. Viewport screenshots are not linear PBR channel data.",
     dict(path=TEXT, region=OBJ, max_dim=INT, exclude_background=BOOL, values=BOOL, full_histogram=BOOL, report_path=TEXT, overwrite=BOOL, detail=DETAIL), "path", True)
tool("compare_images", "Compare two local images: changed pixel percentage, mean/max difference, optional PNG difference map. No Painter state touched.",
     dict(a=TEXT, b=TEXT, threshold=INT, diff_path=TEXT, overwrite=BOOL, detail=DETAIL), "a b", True)
tool("generate_visual_report", "Build a labelled contact sheet and compact analysis report for several real images. Optional report_path; existing report protected unless overwrite=true.",
     dict(images={"type": "array", "items": OBJ}, sheet_width=INT, report_path=TEXT, overwrite=BOOL), "images", True)
tool("validate_pbr", "Validate PBR project or supplied snapshot. Findings carry code, severity (ERROR/WARNING/INFO), message, uid, layer_path, channel, evidence, recommendation and certainty. No automatic fixes.",
     dict(texture_set=TEXT, snapshot=OBJ, detail=DETAIL, limit=LIMIT, offset=INT), [], True)
tool("analyze_project_cost", "Heuristic project structure/cost analysis: layers, effects, masks, depth, procedural sources, repeated resources, expensive filters, anchors, dependency graph, unused channels, recommendations and Texture Set report. Not a GPU/VRAM measurement.",
     dict(TARGET, snapshot=OBJ, detail=DETAIL, limit=LIMIT, offset=INT), [], True)
tool("inspect_resource_usage", "List resources observed in layer sources and procedural parameters, usage counts, repeats and unverified resources. Read-only.",
     dict(TARGET, snapshot=OBJ, detail=DETAIL, limit=LIMIT, offset=INT), [], True)
tool("list_export_profiles", "List built-in texture export profiles: Blender Principled BSDF, Maya Arnold Standard Surface, Unreal Engine, Unity URP, Unity HDRP, Generic Metallic Roughness, Generic Specular Glossiness.",
     dict(detail=DETAIL, limit=LIMIT, offset=INT), [], True)
tool("plan_texture_export", "Preview an export plan/manifest for a profile: formats, bit depths, normal convention, ORM/RMA packing, UDIM, custom template, output paths and conflicts. Never writes files.",
     dict(texture_set=TEXT, texture_sets=STRINGS, profile=TEXT, directory=TEXT, resolution=INT, format=choices("PNG TGA TIFF EXR"), bit_depth=INT, normal_convention=choices("OpenGL DirectX"), packing=TEXT, channels=STRINGS, template=TEXT, udim=BOOL, overwrite=BOOL), "profile directory", True)
tool("export_texture_profile", "The seven new 0.8 profiles support inline channel selection, templates and UDIM names. Legacy presets use native settings. Export textures through a matching native Painter export preset for a profile, with execution only when execute=true, overwrite protection and JSON manifest. If no native preset matches, fails honestly without writing.",
     dict(TARGET, profile=TEXT, directory=TEXT, resolution=INT, format=choices("PNG TGA TIFF EXR"), bit_depth=INT, normal_convention=choices("OpenGL DirectX"), packing=TEXT, channels=STRINGS, template=TEXT, udim=BOOL, overwrite=BOOL, manifest_path=TEXT, execute=BOOL), "profile directory")
tool("export_layer_mask", "Export a layer mask as a native Smart Mask (.spmsk) package or as a labelled viewport display-mode screenshot. Preview by default; existing files require overwrite=true.",
     dict(TARGET, uid=TEXT, directory=TEXT, name=TEXT, mode=choices("spmsk viewport_capture"), overwrite=BOOL, execute=BOOL), "uid directory")
tool("validate_export", "Validate export manifest completeness, file existence, sizes and extra files. Read-only.",
     dict(manifest=OBJ, manifest_path=TEXT, directory=TEXT, detail=DETAIL), [], True)
tool("operation_preflight", "Pre-validate one tool call or a list of steps: schema fields, required arguments, read-only policy, output paths and (when Painter is open) UIDs and resources. Never executes operations.",
     dict(tool=TEXT, arguments=OBJ, steps={"type": "array", "items": OBJ}), [], True)

# ── v0.8.0 tools (35) ────────────────────────────────────────────────────
REGION = {"oneOf": [TEXT, OBJ]}
VECT3 = {"type": "array", "items": FLOAT, "minItems": 3, "maxItems": 3}
OBJLIST = {"type": "array", "items": OBJ}
tool("inspect_geometry_regions", "Inspect mesh names, UDIM tiles, saved regions and region presets for a Texture Set or supplied available meshes/udims. Read-only.",
     dict(TARGET, available=OBJ, limit=LIMIT, offset=INT, detail=DETAIL), [], True)
tool("resolve_region", "Resolve a declarative region (include/exclude mesh patterns, UDIMs, union/intersection/invert) without modifying the project. Empty result is reported explicitly.",
     dict(TARGET, region=REGION, include_meshes=STRINGS, exclude_meshes=STRINGS, udims={"type":"array","items":INT}, selection_mode=choices("intersection union"), invert=BOOL, operation=choices("UNION INTERSECTION SUBTRACT INVERT REPLACE"), regions=OBJLIST, available=OBJ), [], True)
tool("apply_region_mask", "Apply a resolved region as a Geometry Mask to an existing layer. Preview unless execute=true. Stops before mutation on empty selection; meshes and UDIMs cannot be combined in one Painter geometry mask.",
     dict(TARGET, uid=TEXT, region=REGION, include_meshes=STRINGS, exclude_meshes=STRINGS, udims={"type":"array","items":INT}, selection_mode=choices("intersection union"), invert=BOOL, operation=choices("UNION INTERSECTION SUBTRACT INVERT REPLACE"), regions=OBJLIST, execute=BOOL), "uid region")
tool("manage_regions", "Save, list, delete, export or import named declarative regions. Import/export use explicit absolute JSON paths; existing files need overwrite=true.",
     dict(TARGET, action=choices("list save delete export import"), region=REGION, region_name=TEXT, name=TEXT, include_meshes=STRINGS, exclude_meshes=STRINGS, udims={"type":"array","items":INT}, selection_mode=choices("intersection union"), invert=BOOL, operation=choices("UNION INTERSECTION SUBTRACT INVERT REPLACE"), regions=OBJLIST, path=TEXT, overwrite=BOOL, query=TEXT, limit=LIMIT, offset=INT), "action")
tool("inspect_material_dependencies", "Return layer/component dependency graph, missing dependencies, cycles and recommended build order for a material template or inline layers. Read-only.",
     dict(template=TEXT, template_id=TEXT, material=TEXT, layers=OBJLIST, name=TEXT), [], True)
tool("update_material_components", "Preview or apply parameter updates to an existing material group with strategies SKIP_MODIFIED, UPDATE_UNCHANGED, CREATE_VARIANT, EXPLICIT_OVERWRITE. User-edited layers are protected by default; conflicts include uid, layer path, expected/current/proposed values.",
     dict(TARGET, uid=TEXT, name=TEXT, template=TEXT, parameters=OBJ, components=STRINGS, disable_components=STRINGS, strategy=choices("SKIP_MODIFIED UPDATE_UNCHANGED CREATE_VARIANT EXPLICIT_OVERWRITE"), variant_name=TEXT, update_projection=BOOL, rotation=FLOAT, execute=BOOL), [])
tool("compare_material_state", "Compare a live material group against the last build recorded in this Painter session and proposed parameters. Read-only; reports conflicts and user modifications.",
     dict(TARGET, uid=TEXT, name=TEXT, template=TEXT, parameters=OBJ, components=STRINGS, disable_components=STRINGS), [], True)
tool("create_decal", "Plan or create a decal Fill Layer from a local image (PNG/TIFF/TGA/JPEG/EXR/SVG) with projection, transform, roughness/metalness/height, wear/fade and optional region. Preview by default; imports to session unless project_import=true and execute=true.",
     dict(TARGET, decal=OBJ, name=TEXT, image=TEXT, projection=choices("Planar UV Triplanar Spherical Cylindrical"), position=VECT3, rotation=VECT3, scale=VECT3, opacity=NUMBER, roughness=NUMBER, metalness=NUMBER, height=FLOAT, wear=NUMBER, fade=NUMBER, seed=INT, region=REGION, parent_uid=TEXT, group_name=TEXT, project_import=BOOL, execute=BOOL), [])
tool("inspect_decal", "Inspect a decal layer: channels, mask, projection, geometry mask, parameters and registered spec. Read-only.",
     dict(TARGET, uid=TEXT, name=TEXT), [], True)
tool("update_decal", "Preview or update a session-created decal: opacity, roughness, metalness, height, visibility, name/projection. Preview by default.",
     dict(TARGET, uid=TEXT, name=TEXT, opacity=NUMBER, roughness=NUMBER, metalness=NUMBER, height=FLOAT, visible=BOOL, projection=choices("Planar UV Triplanar Spherical Cylindrical"), execute=BOOL), [])
tool("generate_stencil", "Generate technical stencil/marking PNG with RGBA and grayscale mask using local bitmap font + shapes (Latin, digits, Cyrillic), alignment, outline, stencil bridges, deterministic wear/fade/erosion. Preview by default; execute=true writes to absolute output_dir.",
     dict(name=TEXT, text=TEXT, font_size=dict(INT,description="5x7 pixel cell scale, automatically reduced to fit the canvas"), letter_spacing=INT, line_spacing=INT, align=choices("left center right"), color=VECTOR, background={"oneOf":[TEXT, VECTOR]}, outline=INT, outline_color=VECTOR, shapes=OBJLIST, stencil_bridges=BOOL, damage=NUMBER, fade=NUMBER, erosion=NUMBER, seed=INT, width=INT, height=INT, margin_x=INT, margin_y=INT, output_dir=TEXT, directory=TEXT, overwrite=BOOL, execute=BOOL), [])
tool("generate_procedural_texture", "Generate or preview a deterministic tiling procedural texture (20 algorithms) in pure Python. Preview low-res in memory; execute=true writes 8/16-bit PNG (grayscale or optional RGB) with overwrite protection.",
     dict(generator=TEXT, name=TEXT, resolution=INT, width=INT, height=INT, bit_depth=INT, color={"type":"array"}, frequency=FLOAT, octaves=INT, lacunarity=FLOAT, gain=FLOAT, contrast=NUMBER, balance=NUMBER, direction=NUMBER, distortion=NUMBER, density=NUMBER, threshold=NUMBER, invert=BOOL, seed=INT, directory=TEXT, file_name=TEXT, report_path=TEXT, overwrite=BOOL, execute=BOOL), "generator")
tool("list_texture_generators", "List the 20 built-in procedural texture generators, defaults, resolutions and descriptions. Read-only.",
     dict(query=TEXT, detail=DETAIL, limit=LIMIT, offset=INT), [], True)
tool("process_height_normal", "Process linear data maps: height_to_normal (Sobel/central, OpenGL/DirectX, strength, tileable), convert_normal (flip G), normalize_height, merge_heights. Preview by default; execute=true writes absolute output path/directory; no sRGB conversion.",
     dict(action=choices("height_to_normal convert_normal normalize_height merge_heights"), operation=TEXT, input=TEXT, inputs=STRINGS, weights={"type":"array","items":FLOAT}, mode=choices("add max min screen overlay"), strength=FLOAT, normal_strength=FLOAT, method=choices("sobel central"), convention=choices("OpenGL DirectX"), target=choices("OpenGL DirectX"), tileable=BOOL, normalize=BOOL, low_pct=FLOAT, high_pct=FLOAT, max_dim=INT, allow_resize=BOOL, bit_depth=INT, output_path=TEXT, directory=TEXT, file_name=TEXT, overwrite=BOOL, execute=BOOL), [])
tool("generate_damage", "Plan or apply one of 25 procedural damage types (scratches, chips, impacts, rust, weld marks, mud, etc.) with intensity/size/density/scale/seed/direction, optional region/mask/anchor. Height/Normal surface only; geometry is not modified.",
     dict(TARGET, uid=TEXT, damage_type=TEXT, type=TEXT, kind=TEXT, parameters=OBJ, region=OBJ, mask=TEXT, anchor=TEXT, execute=BOOL), [])
tool("inspect_sbsar", "Inspect SBSAR/resource metadata and live source parameters with exact types; ranges/enums are never invented. Read-only.",
     dict(TARGET,resource=TEXT, shelf=TEXT, uid=TEXT, effect_uid=TEXT, channel=TEXT, detail=DETAIL), [], True)
tool("set_sbsar_parameters", "Preview or set dynamically discovered SBSAR source parameters (unknown names rejected). Restores previous values if set_parameters fails. Preview by default.",
     dict(TARGET, uid=TEXT, effect_uid=TEXT, channel=TEXT, parameters=OBJ, execute=BOOL), "uid parameters")
tool("manage_sbsar_presets", "Save/list/delete/compare/export/import named SBSAR parameter presets in memory or explicit absolute JSON files.",
     dict(action=choices("list save delete compare export import"), name=TEXT, resource=TEXT, shelf=TEXT, parameters=OBJ, a=TEXT, b=TEXT, path=TEXT, overwrite=BOOL), "action")
tool("build_resource_catalog", "Search/filter resource shelves or supplied resource metadata by name/type/shelf with pagination and TTL cache. Not an Assets-panel screenshot. Read-only.",
     dict(query=TEXT, resource_type=TEXT, shelf=TEXT, offset=INT, limit=LIMIT, resources=OBJLIST, detail=DETAIL), [], True)
tool("capture_view_series", "Capture custom or standard views (front/back/left/right/top/bottom/diagonals) or a turntable (1-36) with labels and contact sheet. Returns plan by default; execute=true captures real viewport images and restores camera/state.",
     dict(TARGET, count=INT, start_deg=FLOAT, step_deg=FLOAT, elevation_deg=FLOAT, pivot=VECT3, zoom=FLOAT, include_top=BOOL, views=OBJLIST, standard_views=STRINGS, wait_ms=INT, max_size=INT, sheet_width=INT, execute=BOOL), [])
tool("manage_camera_presets", "Save/list/delete/export/import/apply named camera+lighting presets. Apply previews unless execute=true.",
     dict(action=choices("list save delete apply export import"), name=TEXT, preset=OBJ, position=VECT3, rotation=VECT3, fov=FLOAT, zoom=FLOAT, pivot=VECT3, environment=TEXT, exposure=FLOAT, rotation_env=FLOAT, path=TEXT, overwrite=BOOL, execute=BOOL), "action")
tool("evaluate_viewpoints", "Score supplied view images (or capture standard views with execute=true) by contrast, sharpness, clipping, optional mask foreground fill; returns candidate scores and criteria. Scores are heuristic, not artistic quality. Read-only unless capture+execute.",
     dict(images=OBJLIST, mask_path=TEXT, max_dim=INT, exclude_background=BOOL, capture=BOOL, execute=BOOL, standard_views=STRINGS, wait_ms=INT, sheet_width=INT, pivot=VECT3, zoom=FLOAT), [])
tool("compare_reference", "Compare a viewport/reference image pair with MAE, MSE, PSNR, SSIM, palette similarity, local metrics, optional mask and diff/heatmap/report output. Mismatched views are flagged.",
     dict(reference=TEXT, image=TEXT, a=TEXT, b=TEXT, mask_path=TEXT, max_dim=INT, threshold=INT, ignore_alpha=BOOL, exclude_background=BOOL, color_space=TEXT, detail=DETAIL, allow_resize=BOOL, force_pixel_compare=BOOL, diff_path=TEXT, heatmap_path=TEXT, report_path=TEXT, overwrite=BOOL), [])
tool("analyze_texture_maps", "Histogram, dominant colors, local contrast/sharpness, uniformity and border seam discontinuity of a texture image. Read-only.",
     dict(path=TEXT, input=TEXT, max_dim=INT, detail=DETAIL), [], True)
tool("review_material_variants", "Compare material variant images (or capture mutually exclusive live variants with execute=true) with optional reference metrics and candidate selection. Preview by default for live uids.",
     dict(images=OBJLIST, reference=TEXT, uids=STRINGS, select=BOOL, execute=BOOL, wait_ms=INT, max_dim=INT, force_pixel_compare=BOOL), [])
tool("pack_texture_channels", "Pack source maps into RGB/RGBA/GRAY with ORM/RMA/MaskMap or custom channel profiles, invert/constant/default, explicit resize strategy and true 8/16-bit output. Preview by default; execute=true writes PNG + optional manifest, never overwriting by default.",
     dict(profile=TEXT, preset=TEXT, name=TEXT, channels=OBJ, maps=OBJ, mode=choices("RGB RGBA GRAY"), bit_depth=INT, resize=choices("nearest bilinear box"), default=FLOAT, width=INT, height=INT, explicit_resize=BOOL, directory=TEXT, file_name=TEXT, manifest_path=TEXT, overwrite=BOOL, execute=BOOL), [])
tool("export_texture_sets", "Plan or export one/many/all Texture Sets through a matching native Painter export preset, with resolution/format/bit depth, UDIM flag, overwrite protection, manifest and optional post-pack. Preview by default; execute=true writes files.",
     dict(TARGET, texture_sets=STRINGS, profile=TEXT, directory=TEXT, resolution=INT, format=choices("PNG TGA TIFF EXR"), bit_depth=INT, normal_convention=choices("OpenGL DirectX"), packing=TEXT, channels=STRINGS, template=TEXT, udim=BOOL, pack_sources=OBJ, overwrite=BOOL, manifest_path=TEXT, execute=BOOL), "profile directory")
tool("export_isolated_layer", "Export an isolated group as a native smart-material package. Individual layer isolation is UNSUPPORTED (explicit structured limitation). Preview by default; execute=true writes.",
     dict(TARGET, uid=TEXT, directory=TEXT, name=TEXT, overwrite=BOOL, execute=BOOL), "uid directory")
tool("validate_texture_package", "Validate export manifest, file existence/nonzero size, PNG header dimensions/depth and extra files. Read-only.",
     dict(manifest=OBJ, manifest_path=TEXT, directory=TEXT, detail=DETAIL), [], True)
tool("start_operation", "Queue a long CPU-bound operation (procedural_texture, stencil, analyze_image, pack_channels, validate_package, export_plan) in a background worker; returns operation_id immediately. Queued tasks never touch Painter API.",
     dict(type=choices("procedural_texture stencil analyze_image pack_channels validate_package export_plan"), parameters=OBJ), "type")
tool("get_operation_status", "Poll operation state, progress, current step, warnings/errors and result (detail=summary|normal|full). Read-only.",
     dict(operation_id=TEXT, detail=DETAIL), "operation_id", True)
tool("cancel_operation", "Request cooperative cancellation of an operation owned by the same client.", dict(operation_id=TEXT), "operation_id")
tool("list_operations", "List operation queue/history with pagination, optional cleanup of finished records, available types and states. Read-only.",
     dict(detail=DETAIL, include_finished=BOOL, offset=INT, limit=LIMIT, cleanup_completed=BOOL, keep=INT), [], True)
tool("inspect_cache", "Inspect LRU/TTL cache entries, bytes, hit/miss/eviction counters. Read-only.", dict(detail=DETAIL), [], True)
tool("refresh_cache", "Invalidate cache entries (all or by prefix); data rebuilds lazily.", dict(prefix=TEXT), [])

TOOLS.update(EXTENDED)
