"""
Megascans FBX → Blender + RenderMan (RfB) Setup Script
=======================================================
Automates:
  1. FBX import from a Megascans download folder
  2. Subdivision schema configuration (Catmull-Clark, RenderMan-compatible)
  3. MaterialX LaMa shader network with full Megascans PBR texture set

Tested against:
  - Blender 4.x
  - RenderMan for Blender (RfB) 26.x / 25.x
  - Megascans surface assets (albedo, roughness, normal, displacement,
    AO, cavity, fuzz/SSS where present)

Usage:
  1. Open Blender, switch to the Scripting workspace
  2. Paste or load this script, then run it once (Alt+P or the ▶ button)
     to register the panel.
  3. In any 3D Viewport, open the N-panel (N key) → "Megascans RfB" tab.
  4. Pick your asset folder, adjust settings, hit "Run Setup".

  To unregister (e.g. before reloading): run the script again — it
  unregisters any previous version automatically.

Author: generated for Mark @ Melbourne ACM SIGGRAPH
"""

import bpy
import os
from pathlib import Path


# ─────────────────────────────────────────────────────────────────────────────
# SCENE PROPERTIES  (stored in bpy.context.scene, survive undo)
# ─────────────────────────────────────────────────────────────────────────────

class MegascansRfBProperties(bpy.types.PropertyGroup):

    fbx_path: bpy.props.StringProperty(
        name="FBX File",
        description="Path to the Megascans .fbx file (texture folder is derived automatically)",
        subtype="FILE_PATH",
        default="",
    )

    set_render_engine: bpy.props.BoolProperty(
        name="Set Render Engine to RenderMan",
        description="Switch the scene render engine to RenderMan before setup (required for LaMa nodes)",
        default=True,
    )

    material_name: bpy.props.StringProperty(
        name="Material Name",
        description="Leave blank to use the asset folder name",
        default="",
    )

    preferred_resolution: bpy.props.EnumProperty(
        name="Texture Resolution",
        description="Preferred texture resolution (picks highest available match)",
        items=[
            ("8K", "8K", ""),
            ("4K", "4K", ""),
            ("2K", "2K", ""),
            ("1K", "1K", ""),
            ("",   "Any", "Take the first match found"),
        ],
        default="4K",
    )

    subd_render_level: bpy.props.IntProperty(
        name="Render SubD Level",
        description="RenderMan subdivision iterations at render time",
        default=2, min=0, max=6,
    )

    # Texture inventory — populated when FBX path changes
    tex_inventory: bpy.props.StringProperty(default="")   # JSON blob

    # Progress feedback
    progress_msg: bpy.props.StringProperty(default="")

    # Read-only status message written back by the operator
    status_msg: bpy.props.StringProperty(default="")
    status_ok:  bpy.props.BoolProperty(default=True)


# ─────────────────────────────────────────────────────────────────────────────
# DIRECTORY BROWSER OPERATOR
# ─────────────────────────────────────────────────────────────────────────────
#
# Blender's DIR_PATH prop widget navigates INTO folders on confirmation.
# The correct fix is a dedicated operator that uses invoke_props_dialog or,
# better, FileSelectParams with 'files' disabled so the Accept button
# selects the current directory rather than descending into it.
#
# We use bpy.ops.file.directory (Blender 3.6+) which is purpose-built for
# this: it opens the file browser locked to directory selection, and on
# Accept writes the chosen path back via operator properties.

class MEGASCANS_OT_browse_fbx(bpy.types.Operator):
    """Select the Megascans FBX file using Blender's file browser.
    The texture folder is derived automatically from the FBX location."""
    bl_idname  = "megascans_rfb.browse_fbx"
    bl_label   = "Select FBX File"
    bl_options = {"INTERNAL"}

    # fileselect_add requires filepath + filename + filter_glob.
    # Omitting filename can cause silent failures in some Blender builds.
    filepath    : bpy.props.StringProperty(subtype="FILE_PATH")
    filename    : bpy.props.StringProperty()
    directory   : bpy.props.StringProperty(subtype="DIR_PATH")
    filter_glob : bpy.props.StringProperty(default="*.fbx;*.FBX", options={"HIDDEN"})

    def invoke(self, context, event):
        # Seed browser at the directory of the currently set FBX, if any
        current = bpy.path.abspath(context.scene.megascans_rfb.fbx_path)
        if current and os.path.isfile(current):
            self.filepath = current
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        # fileselect_add may deliver path via filepath directly, or via
        # directory + filename separately depending on the Blender build.
        path = self.filepath
        if not path or not os.path.isfile(path):
            path = os.path.join(self.directory, self.filename)
        if path and os.path.isfile(path):
            props = context.scene.megascans_rfb
            props.fbx_path = path
            # Immediately scan for textures so the inventory panel updates
            asset_dir = os.path.dirname(path)
            import json
            inv = _scan_textures(asset_dir, props.preferred_resolution)
            props.tex_inventory = json.dumps(inv)
            self.report({"INFO"}, f"FBX: {os.path.basename(path)}")
        else:
            self.report({"WARNING"}, "No valid FBX file selected")
        return {"FINISHED"}


# ─────────────────────────────────────────────────────────────────────────────
# TEXTURE SCAN UTILITY
# ─────────────────────────────────────────────────────────────────────────────

# Map from logical name → suffixes (mirrors TEX_SUFFIXES on the operator)
_TEX_SUFFIXES = {
    "albedo":       ["_albedo", "_diffuse", "_BaseColor"],
    "roughness":    ["_roughness", "_Roughness"],
    "metalness":    ["_metalness", "_metallic", "_Metalness"],
    "normal":       ["_normal", "_Normal"],
    "normal_bump":  ["_normalbump", "_NormalBump"],
    "displacement": ["_displacement", "_Displacement", "_height", "_Height"],
    "ao":           ["_ao", "_AO", "_ambientocclusion"],
    "cavity":       ["_cavity", "_Cavity"],
    "translucency": ["_translucency", "_Translucency", "_SSS"],
    "fuzz":         ["_fuzz", "_Fuzz"],
    "opacity":      ["_opacity", "_Opacity", "_mask", "_Mask"],
}

def _scan_textures(asset_dir: str, preferred_res: str) -> dict:
    """Return {logical: filepath_or_None} for the given asset directory."""
    import json
    valid_ext = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr", ".tx"}
    result = {}
    for logical, suffixes in _TEX_SUFFIXES.items():
        candidates = []
        for f in Path(asset_dir).iterdir():
            if f.suffix.lower() not in valid_ext:
                continue
            for s in suffixes:
                if s.lower() in f.name.lower():
                    candidates.append(f)
                    break
        found = None
        if candidates:
            if preferred_res:
                pref = [c for c in candidates if preferred_res.lower() in c.name.lower()]
                found = str(pref[0]) if pref else str(candidates[0])
            else:
                found = str(candidates[0])
        result[logical] = found
    return result


# ─────────────────────────────────────────────────────────────────────────────
# NODE RNA DIAGNOSTIC OPERATOR
# ─────────────────────────────────────────────────────────────────────────────

class MEGASCANS_OT_dump_node_props(bpy.types.Operator):
    """Print RNA properties and socket details for all LaMa nodes in the active material"""
    bl_idname = "megascans_rfb.dump_node_props"
    bl_label  = "Dump Node Properties"

    def execute(self, context):
        obj = context.active_object
        if not obj or not obj.active_material:
            self.report({"WARNING"}, "No active material")
            return {"CANCELLED"}

        nt = obj.active_material.node_tree
        target_labels = {"LamaDiffuse", "LamaDielectric", "LamaConductor",
                         "LamaSSS", "LamaMix", "LamaAdd final",
                         "Albedo×AO", "displacement"}

        print("\n" + "═"*60)
        print("  Node RNA Property Dump")
        print("═"*60)

        for n in nt.nodes:
            if n.label not in target_labels and n.bl_idname not in (
                "LamaDiffuseBxdfNode","LamaConductorBxdfNode",
                "LamaDielectricBxdfNode","LamaSSSBxdfNode",
                "LamaMixBxdfNode","LamaAddBxdfNode","PxrMixPatternNode",
                "PxrTexturePatternNode"):
                continue

            print(f"\n  NODE: '{n.name}'  label='{n.label}'  type={n.bl_idname}")

            # RNA properties (excludes built-ins)
            props = []
            for prop in n.bl_rna.properties:
                if prop.identifier in ("rna_type","name","label","inputs",
                                       "outputs","location","width","height",
                                       "mute","hide","select","use_custom_color",
                                       "color","show_options","show_preview",
                                       "show_texture","parent","internal_links",
                                       "type","dimensions","bl_idname",
                                       "bl_label","bl_description","bl_icon",
                                       "bl_static_type","bl_width_default",
                                       "bl_width_min","bl_width_max",
                                       "bl_height_default","bl_height_min",
                                       "bl_height_max"):
                    continue
                try:
                    val = getattr(n, prop.identifier)
                    props.append(f"{prop.identifier} ({prop.type}) = {val}")
                except Exception:
                    props.append(f"{prop.identifier} ({prop.type}) = <unreadable>")
            print(f"    RNA props: {props}")

            # Sockets
            ins  = [(s.name, s.type, s.is_linked) for s in n.inputs]
            outs = [(s.name, s.type) for s in n.outputs]
            print(f"    Inputs:  {ins}")
            print(f"    Outputs: {outs}")

        print("\n" + "═"*60 + "\n")
        self.report({"INFO"}, "Node props dumped — check System Console")
        return {"FINISHED"}


# ─────────────────────────────────────────────────────────────────────────────
# RESCAN TEXTURES OPERATOR
# ─────────────────────────────────────────────────────────────────────────────

class MEGASCANS_OT_rescan_textures(bpy.types.Operator):
    """Re-scan the asset folder for textures at the chosen resolution"""
    bl_idname = "megascans_rfb.rescan_textures"
    bl_label  = "Rescan Textures"

    def execute(self, context):
        import json
        props = context.scene.megascans_rfb
        fbx   = bpy.path.abspath(props.fbx_path)
        if not fbx or not os.path.isfile(fbx):
            self.report({"WARNING"}, "Set an FBX file first")
            return {"CANCELLED"}
        asset_dir = os.path.dirname(fbx)
        inv = _scan_textures(asset_dir, props.preferred_resolution)
        props.tex_inventory = json.dumps(inv)
        found = sum(1 for v in inv.values() if v)
        self.report({"INFO"}, f"Found {found}/{len(inv)} textures")
        return {"FINISHED"}


# ─────────────────────────────────────────────────────────────────────────────
# TOGGLE RENDERMAN OPERATOR
# ─────────────────────────────────────────────────────────────────────────────

class MEGASCANS_OT_toggle_renderman(bpy.types.Operator):
    """Switch the scene render engine to RenderMan (PRMAN_RENDER)"""
    bl_idname = "megascans_rfb.toggle_renderman"
    bl_label  = "Activate RenderMan"

    def execute(self, context):
        try:
            context.scene.render.engine = "PRMAN_RENDER"
            self.report({"INFO"}, "Render engine set to RenderMan")
        except Exception as e:
            self.report({"ERROR"}, f"Could not activate RenderMan: {e}")
        return {"FINISHED"}


# ─────────────────────────────────────────────────────────────────────────────
# N-PANEL
# ─────────────────────────────────────────────────────────────────────────────

class MEGASCANS_PT_material_panel(bpy.types.Panel):
    """Live material adjustment — reads nodes from the active object's material."""
    bl_label       = "Material Adjustments"
    bl_idname      = "MEGASCANS_PT_material_panel"
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "Megascans RfB"
    bl_options     = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        # Only show when a mesh with a material is selected
        obj = context.active_object
        return (obj and obj.type == "MESH" and obj.active_material
                and obj.active_material.use_nodes)

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False

        mat = context.active_object.active_material
        nt  = mat.node_tree

        # ── Node lookup ───────────────────────────────────────────────────
        # RfB LaMa nodes store parameter values as RNA properties on the
        # node itself (not on socket.default_value like Blender nodes do).
        # We use node.<param_name> directly, with a fallback to
        # socket.default_value for any standard float/int sockets.

        def find_node(label):
            return next((n for n in nt.nodes if n.label == label), None)

        # RfB node params are RNA props on the node — row.prop(node, name).
        # split() gives a fixed label column + value column + hint column.
        def row_prop(box, node, prop_name, label, hint=""):
            if node is None:
                return
            try:
                split = box.split(factor=0.5, align=False)
                left  = split.row()
                left.prop(node, prop_name, text=label)
                if hint:
                    split.label(text=hint)
            except Exception as e:
                box.label(text=f"  {label}: <{e}>", icon="ERROR")

        ld       = find_node("LamaDiffuse")
        ldi      = find_node("LamaDielectric")
        lc       = find_node("LamaConductor")
        ls       = find_node("LamaSSS")
        lmx      = find_node("LamaMix metal")
        la_main  = find_node("LamaMix diffuse-spec")
        la_sss   = find_node("LamaAdd sss")
        ao_mix   = find_node("Albedo×AO")
        disp_tex = find_node("displacement")

        any_found = any([ld, ldi, ls])
        layout.operator("megascans_rfb.dump_node_props",
                        text="Dump Node Props to Console", icon="CONSOLE")

        if not any_found:
            layout.label(text="No LaMa nodes found — run Setup first", icon="INFO")
            layout.label(text=f"Active material: {mat.name}", icon="MATERIAL")
            return

        # ── Diffuse ───────────────────────────────────────────────────────
        if ld:
            box = layout.box()
            box.label(text="Diffuse", icon="MAT_SPHERE_SKY")
            row_prop(box, ld, "roughness",       "Roughness",    "0=Lambertian  1=rough")
            row_prop(box, ld, "diffuseExponent",  "Exponent",    "0–1")

        # ── Specular (Dielectric) ─────────────────────────────────────────
        if ldi:
            box = layout.box()
            box.label(text="Specular", icon="LIGHT_SUN")
            box.label(text="Fresnel handles energy balance automatically", icon="INFO")
            row_prop(box, ldi, "roughness",    "Roughness",    "0=mirror  1=rough")
            row_prop(box, ldi, "IOR",          "IOR",          "stone~1.5  glass~1.5  diamond~2.4")
            row_prop(box, ldi, "reflectivity", "Reflectivity", "0.04=typical dielectric")

        # ── Diffuse / Specular blend ──────────────────────────────────────
        if la_main:
            box = layout.box()
            box.label(text="Diffuse / Specular Blend", icon="NODE_MATERIAL")
            box.label(text="0.04=stone/plastic  0.02=skin  0.08=gems", icon="INFO")
            row_prop(box, la_main, "mix", "F0 Mix", "normal-incidence reflectance")

        # ── SSS ───────────────────────────────────────────────────────────
        if ls and la_sss:
            box = layout.box()
            box.label(text="Subsurface (SSS)", icon="OUTLINER_OB_VOLUME")
            row_prop(box, la_sss, "weight2",       "SSS Weight",   "0=off  1=full (raise for skin/wax)")
            row_prop(box, ls,     "sssColor",      "Scatter Color","surface scatter colour")
            row_prop(box, ls,     "sssRadius",     "Radius (RGB)", "scatter dist per channel")
            row_prop(box, ls,     "sssScale",      "Scale",        "overall scatter amount")
            row_prop(box, ls,     "sssAnisotropy", "Anisotropy",   "-1=back  0=even  1=forward")

        # ── Metalness (only if map found) ─────────────────────────────────
        if lmx:
            box = layout.box()
            box.label(text="Metalness", icon="NODE_MATERIAL")
            box.label(text="Driven by texture — adjust map, not slider", icon="INFO")
            if lc:
                row_prop(box, lc, "roughness", "Metal Roughness", "0=mirror  1=rough")

        # ── AO ────────────────────────────────────────────────────────────
        if ao_mix:
            box = layout.box()
            box.label(text="Ambient Occlusion", icon="SHADING_TEXTURE")
            row_prop(box, ao_mix, "mixer", "AO Strength", "0=no AO  1=full AO")

        # ── Displacement ──────────────────────────────────────────────────
        if disp_tex:
            box = layout.box()
            box.label(text="Displacement", icon="MOD_DISPLACE")
            row_prop(box, disp_tex, "alphaScale",  "Scale",    "height multiplier  0–1+")
            row_prop(box, disp_tex, "alphaOffset", "Offset",   "midpoint shift  -1 to 1")
            row_prop(box, disp_tex, "saturation",  "Contrast", "0=flat  1=normal  2+=high")


class MEGASCANS_PT_main_panel(bpy.types.Panel):
    bl_label       = "Megascans → RenderMan"
    bl_idname      = "MEGASCANS_PT_main_panel"
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "Megascans RfB"   # tab name in the N-panel

    def draw(self, context):
        import json
        props = context.scene.megascans_rfb
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False

        # ── FBX file picker ───────────────────────────────────────────────
        box = layout.box()
        box.label(text="Asset", icon="FILEBROWSER")

        fbx_row = box.row(align=True)
        fbx_row.operator("megascans_rfb.browse_fbx", text="", icon="FILEBROWSER")
        if props.fbx_path and os.path.isfile(bpy.path.abspath(props.fbx_path)):
            fname = os.path.basename(props.fbx_path)
            # Truncate from left so asset name is always visible
            fname = fname if len(fname) <= 30 else "…" + fname[-29:]
            fbx_row.label(text=fname, icon="FILE")
        else:
            sub = fbx_row.row()
            sub.alert = False
            sub.label(text="Click to select Megascans FBX…", icon="FILE")

        if props.fbx_path and not os.path.isfile(bpy.path.abspath(props.fbx_path)):
            warn = box.row()
            warn.alert = True
            warn.label(text="FBX file not found", icon="ERROR")

        res_row = box.row(align=True)
        res_row.prop(props, "preferred_resolution", text="Resolution")
        res_row.operator("megascans_rfb.rescan_textures", text="", icon="FILE_REFRESH")

        box.prop(props, "material_name", text="Material")

        # ── Texture inventory ─────────────────────────────────────────────
        if props.tex_inventory:
            try:
                inv = json.loads(props.tex_inventory)
                inv_box = layout.box()
                header = inv_box.row()
                found  = sum(1 for v in inv.values() if v)
                header.label(
                    text=f"Textures  {found}/{len(inv)}",
                    icon="TEXTURE",
                )
                # Group into two columns
                col = inv_box.column(align=True)
                for logical, path in inv.items():
                    row = col.row(align=True)
                    row.scale_y = 0.85
                    if path:
                        row.label(text=logical, icon="CHECKMARK")
                        row.label(text=os.path.basename(path))
                    else:
                        sub = row.row()
                        sub.alert = False
                        sub.label(text=logical, icon="REMOVE")
                        sub.label(text="not found")
            except Exception:
                pass

        # ── Subdivision ───────────────────────────────────────────────────
        box2 = layout.box()
        box2.label(text="RenderMan Subdivision", icon="MOD_SUBSURF")
        box2.prop(props, "subd_render_level", text="Render Levels")
        box2.label(text="Catmull-Clark, render-time only (no modifier)", icon="INFO")

        layout.separator()

        # ── Render engine ─────────────────────────────────────────────────
        box3 = layout.box()
        engine = context.scene.render.engine
        rfb_active = engine == "PRMAN_RENDER"

        status_row = box3.row(align=True)
        status_row.alert = not rfb_active
        status_row.label(
            text="RenderMan Active" if rfb_active else f"Engine: {engine}",
            icon="CHECKMARK" if rfb_active else "ERROR",
        )

        if not rfb_active:
            btn_row = box3.row()
            btn_row.scale_y = 1.3
            btn_row.operator(
                "megascans_rfb.toggle_renderman",
                text="Activate RenderMan",
                icon="PLAY",
            )
        box3.prop(props, "set_render_engine", text="Auto-activate on Run")

        layout.separator()

        # ── Run button ────────────────────────────────────────────────────
        run_row = layout.row()
        run_row.scale_y = 1.6
        run_row.operator(
            "megascans_rfb.run_setup",
            text="Run Setup",
            icon="PLAY",
        )

        # ── Progress + status feedback ────────────────────────────────────
        if props.progress_msg:
            layout.label(text=props.progress_msg, icon="TIME")
        elif props.status_msg:
            icon = "CHECKMARK" if props.status_ok else "ERROR"
            layout.label(text=props.status_msg, icon=icon)


# ─────────────────────────────────────────────────────────────────────────────
# OPERATOR
# ─────────────────────────────────────────────────────────────────────────────

class MEGASCANS_OT_run_setup(bpy.types.Operator):
    bl_idname      = "megascans_rfb.run_setup"
    bl_label       = "Run Megascans RenderMan Setup"
    bl_description = "Import FBX (or use selection), configure SubD, and build LaMa material"
    bl_options     = {"REGISTER", "UNDO"}

    # Internal config assembled from scene properties
    _cfg: dict = {}

    # ── Texture suffix / colorspace tables (static) ───────────────────────
    TEX_SUFFIXES = {
        "albedo":       ["_albedo", "_diffuse", "_BaseColor"],
        "roughness":    ["_roughness", "_Roughness"],
        "metalness":    ["_metalness", "_metallic", "_Metalness"],
        "normal":       ["_normal", "_Normal"],
        "normal_bump":  ["_normalbump", "_NormalBump"],
        "displacement": ["_displacement", "_Displacement", "_height", "_Height"],
        "ao":           ["_ao", "_AO", "_ambientocclusion"],
        "cavity":       ["_cavity", "_Cavity"],
        "translucency": ["_translucency", "_Translucency", "_SSS"],
        "fuzz":         ["_fuzz", "_Fuzz"],
        "opacity":      ["_opacity", "_Opacity", "_mask", "_Mask"],
    }
    # Color space names for ACES/OCIO config shipped with RenderMan + Blender 5
    TEX_COLORSPACE = {
        "albedo":       "Utility - sRGB - Texture",
        "roughness":    "Utility - Raw",
        "metalness":    "Utility - Raw",
        "normal":       "Utility - Raw",
        "normal_bump":  "Utility - Raw",
        "displacement": "Utility - Raw",
        "ao":           "Utility - Raw",
        "cavity":       "Utility - Raw",
        "translucency": "Utility - sRGB - Texture",
        "fuzz":         "Utility - sRGB - Texture",
        "opacity":      "Utility - Raw",
    }

    # ─────────────────────────────────────────────────────────────────────
    # EXECUTE
    # ─────────────────────────────────────────────────────────────────────

    def execute(self, context):
        props = context.scene.megascans_rfb

        fbx_path = bpy.path.abspath(props.fbx_path) if props.fbx_path else ""
        if not fbx_path or not os.path.isfile(fbx_path):
            return self._fail(props, "No FBX file selected — use the Browse button.")

        # Texture folder is always the same directory as the FBX
        asset_dir = os.path.dirname(fbx_path)

        self._cfg = {
            "fbx_path":             fbx_path,
            "asset_dir":            asset_dir,
            "material_name":        props.material_name,
            "preferred_resolution": props.preferred_resolution,
            "subd_render_level":    props.subd_render_level,
            "tex_suffixes":         self.TEX_SUFFIXES,
            "tex_colorspace":       self.TEX_COLORSPACE,
        }

        print("\n" + "═" * 60)
        print("  Megascans → Blender + RenderMan Setup")
        print("═" * 60)

        # Switch render engine to RenderMan if requested / needed
        if props.set_render_engine and context.scene.render.engine != "PRMAN_RENDER":
            try:
                context.scene.render.engine = "PRMAN_RENDER"
                print("  Render engine set to RenderMan (PRMAN_RENDER)")
            except Exception as e:
                return self._fail(props,
                    f"Could not set render engine to RenderMan: {e}\n"
                    "Make sure RenderMan for Blender is installed and enabled in Preferences → Add-ons.")
        elif context.scene.render.engine != "PRMAN_RENDER":
            self.report({"WARNING"},
                "Render engine is not RenderMan — LaMa nodes may not be available.")

        try:
            props.progress_msg = "Importing FBX…"
            mesh_obs = self._import_fbx(fbx_path)

            props.progress_msg = "Scanning textures…"
            mat_name = props.material_name or Path(asset_dir).name or "MegascansMaterial"
            textures = self._collect_textures()

            # Update inventory display with what was actually used
            import json
            props.tex_inventory = json.dumps(
                {k: v for k, v in textures.items()}
            )

            props.progress_msg = "Building LaMa material…"
            mat = self._create_material(mat_name, textures)

            props.progress_msg = "Applying subdivision + material…"
            for obj in mesh_obs:
                self._setup_subdivision(context, obj)
                self._assign_material(obj, mat)

            self._frame_selection(context)
            props.progress_msg = ""

        except Exception as exc:
            props.progress_msg = ""
            return self._fail(props, str(exc))

        props.status_msg = f"✔ Done — {len(mesh_obs)} object(s), material '{mat_name}'"
        props.status_ok  = True
        self.report({"INFO"}, props.status_msg)
        print("═" * 60 + "\n")
        return {"FINISHED"}

    # ─────────────────────────────────────────────────────────────────────
    # HELPERS
    # ─────────────────────────────────────────────────────────────────────

    def _fail(self, props, msg: str):
        props.status_msg = msg
        props.status_ok  = False
        self.report({"ERROR"}, msg)
        return {"CANCELLED"}

    def _import_fbx(self, fbx_path: str) -> list:
        before = set(bpy.data.objects.keys())
        bpy.ops.import_scene.fbx(
            filepath=fbx_path,
            use_custom_normals=True,
            use_image_search=False,
            use_anim=False,
            automatic_bone_orientation=False,
            ignore_leaf_bones=True,
            force_connect_children=False,
            # decimate_factor removed — not present in Blender 4.x FBX importer
        )
        after    = set(bpy.data.objects.keys())
        mesh_obs = [bpy.data.objects[n] for n in (after - before)
                    if bpy.data.objects[n].type == "MESH"]
        print(f"\nImported {len(mesh_obs)} mesh object(s): {fbx_path}")
        if not mesh_obs:
            raise RuntimeError("FBX imported but no mesh objects were created.")
        return mesh_obs

    def _find_texture(self, suffixes: list) -> str | None:
        asset_dir  = self._cfg["asset_dir"]
        preferred  = self._cfg["preferred_resolution"]
        valid_ext  = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr", ".tx"}
        candidates = []
        for f in Path(asset_dir).iterdir():
            if f.suffix.lower() not in valid_ext:
                continue
            for s in suffixes:
                if s.lower() in f.name.lower():
                    candidates.append(f)
                    break
        if not candidates:
            return None
        if preferred:
            pref = [c for c in candidates if preferred.lower() in c.name.lower()]
            if pref:
                return str(pref[0])
        return str(candidates[0])

    def _collect_textures(self) -> dict:
        textures = {}
        for logical, suffixes in self._cfg["tex_suffixes"].items():
            path = self._find_texture(suffixes)
            textures[logical] = path
            label = os.path.basename(path) if path else "NOT FOUND"
            print(f"  [{logical:>14}]  {label}")
        return textures

    def _setup_subdivision(self, context, obj: bpy.types.Object):
        """
        Tag the mesh with RenderMan Catmull-Clark subdivision attributes.
        No Blender SubSurf modifier is added — RenderMan tessellates at render time.
        """
        cfg = self._cfg
        context.view_layer.objects.active = obj
        obj.select_set(True)
        rfb_ok = False

        # RfB 26.x
        try:
            obj.renderman.primitive_type    = "SUBDIVISION_MESH"
            obj.renderman.subd_render_level = cfg["subd_render_level"]
            obj.renderman.subd_creasemethod = "chaikin"
            rfb_ok = True
            print(f"  RfB SubD: primitive_type=SUBDIVISION_MESH on '{obj.name}'")
        except AttributeError:
            pass

        # RfB 25.x fallback
        if not rfb_ok:
            try:
                obj.renderman.export_subdivision = True
                obj.renderman.subd_render_level  = cfg["subd_render_level"]
                rfb_ok = True
                print(f"  RfB SubD: export_subdivision=True on '{obj.name}'")
            except AttributeError:
                pass

        # Raw Ri custom properties fallback (any RfB version)
        if not rfb_ok:
            obj["ri:Ri:SubdivisionMesh"]       = "catmull-clark"
            obj["ri:Ri:SubdivisionMeshLevels"] = cfg["subd_render_level"]
            print(f"  SubD via custom Ri props on '{obj.name}'")

    def _assign_material(self, obj: bpy.types.Object, mat: bpy.types.Material):
        obj.data.materials.clear()
        obj.data.materials.append(mat)
        print(f"  Material '{mat.name}' → '{obj.name}'")

    def _frame_selection(self, context):
        for area in context.screen.areas:
            if area.type == "VIEW_3D":
                region = next((r for r in area.regions if r.type == "WINDOW"), None)
                if region:
                    with context.temp_override(area=area, region=region):
                        bpy.ops.view3d.view_selected()
                break

    # ─────────────────────────────────────────────────────────────────────
    # MATERIAL / SHADER NETWORK
    # ─────────────────────────────────────────────────────────────────────

    def _create_material(self, mat_name: str, textures: dict) -> bpy.types.Material:
        """
        Build a physically correct LaMa network for a Megascans dielectric surface.

        Network (simplified for correctness):
          PxrTexture (albedo × AO via PxrMix) ──► LamaDiffuse.diffuseColor
          PxrTexture (roughness)               ──► LamaDiffuse.roughness
                                               ──► LamaDielectric.roughness
          PxrNormalMap                         ──► all lobes .normal
          LamaDiffuse + LamaDielectric         ──► LamaAdd ──► RendermanOutput.bxdf_in
          PxrTexture (displacement).resultR    ──► RendermanOutput.displace_in

        Notes:
          - No LamaConductor by default — Megascans surfaces are dielectric.
            Metalness map drives a LamaMix if one is found.
          - LamaDielectric handles Fresnel energy balance internally — no manual
            weight juggling needed between diffuse and specular.
          - LamaSSS is included but weighted at 0 by default; raise sssWeight
            in the panel for organic/translucent assets.
        """
        mat = bpy.data.materials.get(mat_name) or bpy.data.materials.new(name=mat_name)
        mat.use_nodes = True
        try:
            mat.renderman.use_renderman_nodes = True
        except AttributeError:
            pass

        nt = mat.node_tree
        nt.nodes.clear()
        cfg = self._cfg

        def add(bl_id, loc, label=""):
            n = nt.nodes.new(type=bl_id)
            n.location = loc
            if label:
                n.label = label
            return n

        def link(fn, fs, tn, ts):
            try:
                nt.links.new(fn.outputs[fs], tn.inputs[ts])
            except KeyError as e:
                print(f"    ⚠ Link skipped: {e}  ({fn.name} → {tn.name})")

        def safe_link(fn, fs, tn, ts):
            if fn and tn:
                link(fn, fs, tn, ts)

        def pxr_tex(logical, loc):
            path = textures.get(logical)
            if not path:
                print(f"    — '{logical}' not found, skipping")
                return None
            try:
                n = add("PxrTexturePatternNode", loc, label=logical)
                n.filename = path
                return n
            except Exception as e:
                print(f"    ⚠ PxrTexturePatternNode failed for '{logical}': {e}")
                return None

        # ── Output ───────────────────────────────────────────────────────────
        out = add("RendermanOutputNode", (1000, 0), "Output")

        # ── Textures ─────────────────────────────────────────────────────────
        n_albedo = pxr_tex("albedo",       (-800,  400))
        n_rough  = pxr_tex("roughness",    (-800,  100))
        n_normal = pxr_tex("normal",       (-800, -150))
        n_ao     = pxr_tex("ao",           (-800, -400))
        n_disp   = pxr_tex("displacement", (-800,  700))
        n_metal  = pxr_tex("metalness",    (-800, -650))

        # ── AO multiply via PxrMix ────────────────────────────────────────────
        # lerp(black, albedo, AO) approximates albedo × AO
        n_albedo_ao = None
        if n_albedo and n_ao:
            try:
                n_albedo_ao = add("PxrMixPatternNode", (-450, 400), "Albedo×AO")
                link(n_albedo, "resultRGB", n_albedo_ao, "color2")
                link(n_ao,     "resultR",   n_albedo_ao, "mixer")
            except Exception as e:
                print(f"    ⚠ AO mix failed: {e}")

        albedo_node   = n_albedo_ao if n_albedo_ao else n_albedo
        albedo_socket = "resultRGB"

        # ── Normal decode ─────────────────────────────────────────────────────
        n_nrm = None
        if n_normal:
            try:
                n_nrm = add("PxrNormalMapPatternNode", (-450, -150), "NormalMap")
                link(n_normal, "resultRGB", n_nrm, "inputRGB")
            except Exception as e:
                print(f"    ⚠ PxrNormalMapPatternNode failed: {e}")

        # ── Displacement ──────────────────────────────────────────────────────
        if n_disp:
            link(n_disp, "resultR", out, "displace_in")

        # ── LaMa lobes ───────────────────────────────────────────────────────
        #
        #  DIFFUSE
        ld = add("LamaDiffuseBxdfNode", (100, 300), "LamaDiffuse")
        ld.roughness = 0.0          # Oren-Nayar roughness — 0 = Lambertian

        #  DIELECTRIC SPECULAR
        ldi = add("LamaDielectricBxdfNode", (100, 0), "LamaDielectric")
        ldi.IOR          = 1.5      # Good default for stone/rock
        ldi.reflectivity = 0.04     # F0 for most dielectrics
        ldi.roughness    = 0.3      # Will be overridden by texture if found

        #  SSS — off by default, raise weight in panel for organic assets
        ls = add("LamaSSSBxdfNode", (100, -350), "LamaSSS")
        ls.sssScale = 0.1           # Very subtle by default

        #  Wire textures → lobes
        safe_link(albedo_node, albedo_socket, ld,  "diffuseColor")
        safe_link(n_rough,     "resultR",     ld,  "roughness")
        safe_link(n_rough,     "resultR",     ldi, "roughness")
        safe_link(albedo_node, albedo_socket, ls,  "sssColor")

        if n_nrm:
            safe_link(n_nrm, "resultN", ld,  "diffuseNormal")
            safe_link(n_nrm, "resultN", ldi, "dielectricNormal")
            safe_link(n_nrm, "resultN", ls,  "sssNormal")

        # ── Combine lobes ────────────────────────────────────────────────────
        #
        #  LamaMix: blend diffuse and dielectric specular using Fresnel
        #  mix=0 → material1 (diffuse), mix=1 → material2 (specular)
        #  We drive mix with a Fresnel-like value from LamaDielectric's
        #  reflectivity (0.04 for most dielectrics) — but since we can't
        #  easily extract Fresnel as a pattern, we use LamaMix at mix=0.04
        #  as a starting approximation. This keeps energy bounded.
        #
        #  Physically: at normal incidence a dielectric reflects ~4% and
        #  transmits 96% to diffuse. LamaMix at mix=0.04 approximates this.
        la_main = add("LamaMixBxdfNode", (500, 150), "LamaMix diffuse-spec")
        la_main.mix = 0.04          # F0 for typical dielectric — adjust with IOR
        safe_link(ld,  "bxdf_out", la_main, "material1")
        safe_link(ldi, "bxdf_out", la_main, "material2")

        #  LamaAdd: main + SSS (SSS weight=0 by default)
        la_sss = add("LamaAddBxdfNode", (750, 50), "LamaAdd sss")
        la_sss.weight1 = 1.0
        la_sss.weight2 = 0.0        # Raise in panel for organic assets
        safe_link(la_main, "bxdf_out", la_sss, "material1")
        safe_link(ls,      "bxdf_out", la_sss, "material2")

        #  Optional metalness mix — only wired if metalness map found
        if n_metal:
            lc = add("LamaConductorBxdfNode", (100, -650), "LamaConductor")
            lc.roughness = 0.3
            safe_link(n_rough, "resultR", lc, "roughness")
            if n_nrm:
                safe_link(n_nrm, "resultN", lc, "conductorNormal")

            lmx = add("LamaMixBxdfNode", (750, -200), "LamaMix metal")
            lmx.mix = 0.0
            safe_link(la_sss,  "bxdf_out", lmx, "material1")
            safe_link(lc,      "bxdf_out", lmx, "material2")
            safe_link(n_metal, "resultR",  lmx, "mix")
            safe_link(lmx,     "bxdf_out", out, "bxdf_in")
        else:
            safe_link(la_sss, "bxdf_out", out, "bxdf_in")

        print(f"\n  Material '{mat_name}' built (pure RfB, dielectric-first).")
        return mat


# ─────────────────────────────────────────────────────────────────────────────
# REGISTRATION
# ─────────────────────────────────────────────────────────────────────────────

_CLASSES = (
    MegascansRfBProperties,
    MEGASCANS_OT_browse_fbx,
    MEGASCANS_OT_dump_node_props,
    MEGASCANS_OT_rescan_textures,
    MEGASCANS_OT_toggle_renderman,
    MEGASCANS_PT_main_panel,
    MEGASCANS_PT_material_panel,
    MEGASCANS_OT_run_setup,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.megascans_rfb = bpy.props.PointerProperty(
        type=MegascansRfBProperties
    )
    print("Megascans RfB panel registered  →  N-panel › 'Megascans RfB' tab")


def unregister():
    for cls in reversed(_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
    if hasattr(bpy.types.Scene, "megascans_rfb"):
        del bpy.types.Scene.megascans_rfb


# Auto-unregister previous version when script is re-run in
# the Scripting editor. When loaded as an installed add-on,
# Blender calls register() via __init__.py instead.
if __name__ == "__main__":
    try:
        unregister()
    except Exception:
        pass
    register()
