"""Verification: prove things about a design using KiCad's own tools.

The rule this package exists to enforce is in the source project's own field
manual: *"Do not call agreement between two tools using the same transform
independent validation."*  So nothing here checks our IR against our IR.  The
oracle in :mod:`kicad_fusion.verify.parity` compares our intent against a netlist
that KiCad itself produced.
"""
