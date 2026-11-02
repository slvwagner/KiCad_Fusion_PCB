"""JSON-safe CAD tokens, parsed by the package's KiCad grammar reader.

Quoted atoms retain their quotes in serialized delta reports. This preserves
the distinction between a numeric string property and a coordinate after JSON
round trips; it is an adapter, not a second s-expression parser.
"""
import json
from ..ir.sexpr import Q, parse


def parse_sexpr(text):
    def tokens(node):
        if isinstance(node, list):
            return [tokens(v) for v in node]
        return json.dumps(str(node), ensure_ascii=False) if isinstance(node, Q) else node
    return tokens(parse(text))


def emit(node):
    return '(' + ' '.join(emit(v) for v in node) + ')' if isinstance(node, list) else str(node)
