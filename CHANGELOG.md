# Changelog

All notable changes to this project will be documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

---

## [0.1.1] — 2025

### Fixed

- Double registration error (`already registered as a subclass 'MegascansRfBProperties'`)
  when loaded as an installed add-on. Auto-register call in `megascans_renderman_setup.py`
  is now guarded by `if __name__ == "__main__"` so it only fires when run directly
  from the Scripting editor, not when imported by `__init__.py`.

---

## [0.1.0] — 2025

### Initial release

- FBX import via OS-native file browser (filtered to `.fbx`)
- Automatic texture discovery for all Megascans map types
- RenderMan Catmull-Clark subdivision tagging (no Blender SubSurf modifier)
- LaMa shader network using only RfB-native nodes:
  - `PxrTexturePatternNode`, `PxrNormalMapPatternNode`, `PxrMixPatternNode`
  - `LamaDiffuseBxdfNode`, `LamaDielectricBxdfNode`, `LamaSSSBxdfNode`
  - `LamaMixBxdfNode`, `LamaAddBxdfNode`
- ACES/OCIO color space handling (`Utility - sRGB - Texture` / `Utility - Raw`)
- Live material adjustment panel with hints
- Render engine activation button
- Texture inventory display with per-map found/not-found status
- Rescan textures button
- Node property diagnostic dump operator
- Tested on Blender 5.0 + RfB 26.x, Windows
