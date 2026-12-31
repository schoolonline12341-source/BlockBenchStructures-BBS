"""CLI-Anything harness package for Bedrock Forge.

The harness entry point ``cli-anything-bedrock-forge`` is the same Click
command tree as ``bedrock-forge`` / ``forge`` (see :mod:`bedrock_forge.cli`),
run with ``invoke_without_command=True`` so bare invocation starts the REPL.
The Agent Skill lives inside the installed package at
``cli_anything/bedrock_forge/skills/bedrock-forge/SKILL.md``.
"""

from __future__ import annotations

from pathlib import Path

from bedrock_forge.cli import main

SKILL_PATH = Path(__file__).resolve().parent / "skills" / "bedrock-forge" / "SKILL.md"

__all__ = ["main", "SKILL_PATH"]
