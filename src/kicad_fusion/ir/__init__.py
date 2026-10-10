"""Format readers and writers: s-expressions, specs, EAGLE XML, KiCad files.

Modules here translate between bytes on disk and in-memory trees.  They make no
electrical or layout decisions; anything that decides where a part goes or what
a net is called belongs in ``synth/`` instead.
"""
