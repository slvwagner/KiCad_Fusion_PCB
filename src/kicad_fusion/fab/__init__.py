"""The fabrication gate: prove a design is fabrication-ready, or say it isn't.

This package exists to make "fabrication-ready" a *gate* rather than a phrase.
``gate.py`` runs the clauses; ``export.py`` drives KiCad's own export set;
``stackup.py`` reads the layer stack a board declares; ``derate.py`` turns
geometry into labelled ampacity and impedance *estimates*.  Everything that cannot
be verified is reported as ``not_verified`` -- never assumed, never waved away.
"""
