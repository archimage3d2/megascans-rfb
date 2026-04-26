# Megascans → RenderMan for Blender

A Blender add-on that automates importing [Megascans](https://www.fab.com/megascans) / Fab assets and building a physically correct **LaMa MaterialX shader network** for [RenderMan for Blender (RfB)](https://renderman.pixar.com/renderman-for-blender).

![Panel screenshot placeholder](docs/panel_screenshot.png)

---

## Features

- **FBX import** via Blender's native file browser (filtered to `.fbx`)
- **Automatic texture discovery** — scans the asset folder for all Megascans map types (albedo, roughness, normal, displacement, AO, cavity, fuzz, opacity) at your preferred resolution
- **RenderMan subdivision** — tags the imported mesh with Catmull-Clark SubD attributes directly, no Blender SubSurf modifier
- **LaMa shader network** built entirely from RfB-native nodes:
  - `PxrTexturePatternNode` for all maps
  - `PxrNormalMapPatternNode` for tangent-space normals
  - `LamaDiffuse` + `LamaDielectric` + `LamaSSS` + `LamaMix`
  - AO multiply via `PxrMixPatternNode`
  - Displacement wired to `RendermanOutputNode.displace_in`
- **Live material panel** — adjust shader parameters on selected objects without re-running setup
- **Render engine toggle** — activate RenderMan directly from the N-panel

---

## Requirements

| Software | Version |
|---|---|
| Blender | 4.0 or later (tested on 5.0) |
| RenderMan for Blender (RfB) | 26.x |
| Megascans assets | Surface or 3D scan assets from Fab / Bridge |

> **Note:** The FBX importer in Blender 5.0 conflicts with RfB's Python environment. If you hit an import error, use Blender's File → Import → FBX manually first, then run Setup with your object selected.

---

## Installation

### As a Blender add-on (recommended)

1. Download the latest release zip from the [Releases](../../releases) page
2. In Blender: **Edit → Preferences → Add-ons → Install**
3. Select the downloaded zip
4. Enable **"Megascans → RenderMan (LaMa)"** in the add-on list

### As a script (development / quick use)

1. Open Blender's **Scripting** workspace
2. Load or paste `megascans_renderman_setup.py`
3. Run it once with **Alt+P** to register the panel
4. Find the **Megascans RfB** tab in any 3D Viewport N-panel

---

## Usage

1. **Activate RenderMan** — use the *Activate RenderMan* button in the panel, or set it manually in Render Properties
2. **Browse** — click the folder icon to select your Megascans `.fbx` file. The texture folder is derived automatically from the same directory
3. **Check texture inventory** — the panel shows which maps were found at your chosen resolution
4. **Adjust settings** — set subdivision level, preferred resolution, and material name
5. **Run Setup** — imports the FBX, tags SubD attributes, builds the LaMa network, and assigns the material

### Material Adjustments panel

With a mesh object selected that has a LaMa material applied, the **Material Adjustments** sub-panel becomes active. All controls are live — changes apply immediately without re-running setup:

- **Diffuse** — roughness, Oren-Nayar exponent
- **Specular** — roughness, IOR, reflectivity (F0)
- **Diffuse/Specular blend** — F0 mix (0.04 = typical stone/plastic)
- **SSS** — weight, scatter colour, radius, scale, anisotropy
- **AO Strength** — controls the PxrMix AO multiply
- **Displacement** — scale, offset, contrast via PxrTexture alpha controls

---

## Shader Network

```
PxrTexture (albedo) ──┐
PxrTexture (ao)     ──┤ PxrMix (×AO) ──► LamaDiffuse.diffuseColor
                                     └──► LamaSSS.sssColor

PxrTexture (roughness) ──► LamaDiffuse.roughness
                       └──► LamaDielectric.roughness

PxrTexture (normal) ──► PxrNormalMap ──► all lobes .normal

LamaDiffuse ──┐
              ├──► LamaMix (F0~0.04) ──► LamaAdd ──► RendermanOutput.bxdf_in
LamaDielectric┘                          ↑
                         LamaSSS (w=0) ──┘

PxrTexture (displacement).resultR ──► RendermanOutput.displace_in
```

If a metalness map is present, a `LamaConductor` + `LamaMix` layer is added automatically.

---

## Known Issues & Limitations

- **Blender 5.0 + RfB FBX conflict** — the FBX importer crashes due to a `bpy.app.translations` conflict with RfB's Python environment. Import manually via File → Import → FBX as a workaround
- **LaMa node socket names vary** — tested against RfB 26.x. Earlier versions may use different socket/property names. Use the *Dump Node Props to Console* button in the Material Adjustments panel to diagnose
- **Color spaces** — assumes an ACES/OCIO config (shipped with RfB). Color maps use `Utility - sRGB - Texture`, data maps use `Utility - Raw`
- **Single material** — currently assigns one material to all imported meshes. Multi-material LOD sets are not yet supported
- **Displacement** — wired as a scalar via `PxrTexture.resultR → displace_in`. No `PxrDisplace` node is available in RfB 26 for Blender

---

## Roadmap

- [ ] LOD selector for multi-mesh FBX imports
- [ ] `LamaLayer` support when available in RfB
- [ ] Proper `PxrDisplace` displacement once RfB exposes it
- [ ] Resolution auto-detect from folder scan
- [ ] Support for Megascans 3D assets (multi-material)
- [ ] Export preset materials as `.rman` archives

---

## Contributing

Issues and pull requests welcome. If you're running a different version of RfB, please paste the output of *Dump Node Props to Console* in your issue report — it makes diagnosing socket name differences much faster.

---

## License

MIT — see [LICENSE](LICENSE)

---

## Credits

Developed with [Melbourne ACM SIGGRAPH](https://melbourne.siggraph.org/)
