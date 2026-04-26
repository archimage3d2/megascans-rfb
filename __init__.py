"""
Megascans → RenderMan for Blender (RfB)
========================================
Blender add-on that automates importing Megascans FBX assets and building
a physically correct LaMa MaterialX shader network for RenderMan.

Tested against:
  - Blender 5.0
  - RenderMan for Blender (RfB) 26.x
  - Megascans surface assets from Fab / Bridge

Author: Mark Wheeler (archimage3d2) — Melbourne ACM SIGGRAPH
License: MIT
"""

bl_info = {
    "name":        "Megascans → RenderMan (LaMa)",
    "author":      "Mark Wheeler",
    "version":     (0, 1, 0),
    "blender":     (4, 0, 0),
    "location":    "3D Viewport → N-panel → Megascans RfB",
    "description": "Import Megascans FBX assets and build a LaMa MaterialX "
                   "shader network for RenderMan for Blender (RfB)",
    "warning":     "Requires RenderMan for Blender (RfB) 26.x to be installed "
                   "and active. Work in progress — material node names may vary "
                   "between RfB versions.",
    "doc_url":     "https://github.com/archimage3d2/megascans-rfb",
    "tracker_url": "https://github.com/archimage3d2/megascans-rfb/issues",
    "category":    "Import-Export",
}

# The add-on is a single-file implementation.
# When installed as a zip, Blender loads this __init__.py which re-exports
# everything from megascans_renderman_setup.py.

from .megascans_renderman_setup import register, unregister
