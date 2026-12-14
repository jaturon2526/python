"""What the desktop screens share and that has nothing to do with drawing
them: reading/writing the config form, encrypting passwords on save, running
Generate / Read from .wfd / Test Formatter off the UI thread.

Nothing in this package imports tkinter, customtkinter or Qt - the
CustomTkinter window (`gui.py`) and the PySide6 window (planned) both use it,
and it is tested without opening a window.
"""
