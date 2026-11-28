"""Agent-driven KiCad schematic and PCB generation from a spec.

Layering (see the plan for the full rationale):

    ir/       reads and writes file formats; no design decisions
    libs/     resolves a spec component to a KiCad symbol and footprint
    synth/    places, partitions and wires a design
    emit/     writes design objects out as KiCad files
    verify/   proves things about the result using KiCad's own tools
    fab/      exports and gates the fabrication-ready claim

Nothing in this package may import from ``vendor/``; vendored code is a frozen
reference reached only through an adapter in the layer that needs it.
"""

__version__ = "0.2.0"

# ``import OCP`` anywhere in the process resolves through the owned, hash-checked
# bindings (see kicad_fusion.ocp).  Registering the finder costs nothing; the tree
# is only looked at when OCP is first imported.
from . import ocp as _ocp  # noqa: E402

_ocp.install()
