"""Bedrock Forge: AI-native, headless Minecraft Bedrock 3D structure editor.

Core concepts (see GLOSSARY.md):
- *voxel*: one integer grid cell
- *palette* / *palette index*: deduped block permutation table and its integer reference
- *primary layer* / *secondary layer*: Bedrock's two block-index layers
- *structure void*: index ``-1``, leave existing world block untouched
- *block state*: ``minecraft:`` identifier plus Bedrock state properties
- *recipe*: declarative, reproducible build description
- *generator*: parameterized code that emits a recipe or voxels
- *session*: undoable editing state
- *check*: automated structural or format assertion

Not an official Minecraft product. Not affiliated with Mojang or Microsoft.
"""

__version__ = "0.2.0"

__all__ = ["__version__"]
