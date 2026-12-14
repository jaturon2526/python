"""inspirecli - Python port of the Kotlin `inspire-cli-generator` project.

Builds InspireCLI (Quadient Inspire Designer) command lines from a YAML config
and runs them, with both a CLI mode and a desktop GUI.
"""

# Single source of the program version: shown in the window title and the
# About dialog, logged by the CLI, and stamped into the .exe's file
# properties by build_exe.spec. CI refuses a release tag vX.Y.Z that doesn't
# match it - bump this together with the tag.
__version__ = "1.17.2"
