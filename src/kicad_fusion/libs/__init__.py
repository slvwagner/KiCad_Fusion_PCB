"""Resolve a spec's parts to KiCad library symbols and footprints.

The step the source project never had.  It wrote ``.kicad_sym`` files from symbol
geometry embedded in an EAGLE schematic, but never read one back -- so mapping a
part to a library symbol, and knowing its pins, had no code to port.  ``extends``
alone makes it the risky half: 170 of 223 libraries use it.

Nothing here imports from ``vendor/``.
"""
