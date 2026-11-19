"""Unit tests for review.derived3d: outline dedupe and the glb z-mirror."""

import json
import struct
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.ir.sexpr import Node, Q, dumps, parse
from kicad_fusion.review.derived3d import dedupe_edge_cuts, mirror_gl_z


def edge_lines(tree_list):
    return [n for n in tree_list if isinstance(n, Node)
            and n[0] in ('gr_line', 'gr_arc', 'gr_circle',
                         'fp_line', 'fp_arc', 'fp_circle')
            and any(isinstance(c, Node) and c[0] == 'layer' and str(c[1]) == 'Edge.Cuts'
                    for c in n)]


class DedupeEdgeCutsTest(unittest.TestCase):
    def test_matching_silkscreen_circle_is_not_an_outline_duplicate(self):
        silk='(gr_circle (center 37 -7.5) (end 39.25 -7.5) (layer "F.SilkS"))'
        tree=self.board([silk],[(0,0,2.25,0)])
        self.assertEqual(dedupe_edge_cuts(tree),[])

    def board(self, extra_shapes, fp_shapes, fp_ref='U$1'):
        lines = ''.join(
            f'(gr_line (start {a} 0) (end {b} -50) (stroke (width 0.1) (type solid)) (layer "Edge.Cuts"))\n'
            for a, b in ((0, 0), (135, 0), (135, -50), (0, -50)))
        props = ('(property "Reference" "' + fp_ref + '" (at 0 0 0) (layer "F.SilkS"))\n        ')
        fp = props + ''.join(
            f'(fp_circle (center {a} {b}) (end {c} {d}) (stroke (width 0.01) (type solid)) (fill no) (layer "Edge.Cuts"))\n'
            for a, b, c, d in fp_shapes)
        gr = ''.join(extra_shapes)
        text = ('(kicad_pcb\n'
                + lines + gr
                + f'(footprint "HOLE" (layer "F.Cu") (at 37 -7.5)\n        {fp})\n'
                + ')\n')
        return parse(text)

    def test_removes_only_board_level_duplicate(self):
        duplicate = ('(gr_circle (center 37 -7.5) (end 39.25 -7.5) (stroke (width 0.1524) '
                     '(type solid)) (fill no) (layer "Edge.Cuts"))')
        distinct = ('(gr_circle (center 100 -40) (end 101 -40) (stroke (width 0.1524) '
                    '(type solid)) (fill no) (layer "Edge.Cuts"))')
        tree = self.board([duplicate, distinct], [(0, 0, 2.25, 0)])
        before = len(edge_lines(list(tree)))
        report = dedupe_edge_cuts(tree)
        after = len(edge_lines(list(tree)))
        self.assertEqual(after, before - 1)
        self.assertEqual(len(report), 1)
        self.assertEqual(report[0]['kind'], 'gr_circle')
        self.assertEqual(report[0]['kept_in'], 'U$1')
        # the distinct board-level circle survives
        circles = [c for c in edge_lines(list(tree)) if c[0] == 'gr_circle']
        self.assertEqual(len(circles), 1)
        self.assertEqual(float(circles[0][1].children[0][1])
                         if hasattr(circles[0][1], 'children') else 0, 0)

    def test_keeps_footprint_copy(self):
        duplicate = ('(gr_circle (center 37 -7.5) (end 39.25 -7.5) (stroke (width 0.1524) '
                     '(type solid)) (fill no) (layer "Edge.Cuts"))')
        tree = self.board([duplicate], [(0, 0, 2.25, 0)])
        dedupe_edge_cuts(tree)
        fps = [n for n in tree if isinstance(n, Node) and n[0] == 'footprint']
        fp_shapes = [n for n in fps[0] if isinstance(n, Node) and n[0] == 'fp_circle']
        self.assertEqual(len(fp_shapes), 1)
        top_circles = [n for n in tree
                       if isinstance(n, Node) and n[0] == 'gr_circle']
        self.assertEqual(top_circles, [])

    def test_unmatched_shapes_untouched(self):
        distinct = ('(gr_circle (center 100 -40) (end 101 -40) (stroke (width 0.1524) '
                    '(type solid)) (fill no) (layer "Edge.Cuts"))')
        tree = self.board([distinct], [(0, 0, 2.25, 0)])
        report = dedupe_edge_cuts(tree)
        self.assertEqual(report, [])
        self.assertEqual(len(edge_lines(list(tree))), 5)


class MirrorGlZTest(unittest.TestCase):
    def test_nested_rotations_and_matrices_preserve_reflected_world_bounds(self):
        from kicad_fusion.review.derived3d import _write_glb
        from kicad_fusion.review.step3d import glb_component_bounds
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'nested.glb';self.build_glb(path)
            raw=path.read_bytes();length=struct.unpack('<I',raw[12:16])[0]
            doc=json.loads(raw[20:20+length]);binary=raw[28+length:]
            doc['nodes'][0].pop('translation')
            doc['nodes'][0]['matrix']=[0,1,0,0,0,0,1,0,1,0,0,0,.001,0,-.002,1]
            doc['nodes'].append({'children':[0], 'matrix':[1,0,0,0,0,0,1,0,0,-1,0,0,3,4,5,1]})
            doc['scenes'][0]['nodes']=[1];_write_glb(path,doc,binary)
            before=glb_component_bounds(path,{'part'})['part']
            mirror_gl_z(path)
            after=glb_component_bounds(path,{'part'})['part']
            expected=[before[0],before[1],-before[5],before[3],before[4],-before[2]]
            for actual,want in zip(after,expected):self.assertAlmostEqual(actual,want,places=6)

    def build_glb(self, path):
        positions = [10.0, 0.0, -5.0, 20.0, 0.0, 5.0, 30.0, 0.0, 0.0]
        normals = [0.0, 0.0, -1.0, 0.0, 0.0, 1.0, 1.0, 0.0, 0.0]
        indices = [0, 1, 2]
        binary = bytearray()
        views = []

        def add(vals, typ, comp):
            while len(binary) % 4:
                binary.append(0)
            bv = dict(buffer=0, byteOffset=len(binary),
                      byteLength=len(vals) * comp * 4)
            binary.extend(struct.pack('<%dd' % 0, *[]) if False else b'')
            return len(vals), typ, comp, binary

        raw_pos = struct.pack('<9f', *positions)
        raw_norm = struct.pack('<9f', *normals)
        raw_ind = struct.pack('<3I', *indices)
        offset = 0
        doc = {'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0]}],
               'nodes': [{'name': 'part', 'mesh': 0,
                          'translation': [0.001, 0.0, -0.002]}],
               'meshes': [{'primitives': [
                   dict(attributes={'POSITION': 0, 'NORMAL': 1}, indices=2, mode=4)]}],
               'accessors': [
                   dict(bufferView=0, componentType=5126, count=3, type='VEC3',
                        min=[0.01, 0.0, -0.005], max=[0.03, 0.0, 0.005]),
                   dict(bufferView=1, componentType=5126, count=3, type='VEC3'),
                   dict(bufferView=2, componentType=5125, count=3, type='SCALAR')],
               'bufferViews': [
                   dict(buffer=0, byteOffset=offset, byteLength=36),
                   dict(buffer=0, byteOffset=offset + 36, byteLength=36),
                   dict(buffer=0, byteOffset=offset + 72, byteLength=12)],
               'buffers': [{'byteLength': 84}]}
        binary = bytearray(raw_pos + raw_norm + raw_ind)
        doc['buffers'][0]['byteLength'] = len(binary)
        js = json.dumps(doc, separators=(',', ':')).encode()
        js += b' ' * ((-len(js)) % 4)
        while len(binary) % 4:
            binary.append(0)
        head = struct.pack('<III', 0x46546c67, 2, 28 + len(js) + len(binary))
        head += struct.pack('<II', len(js), 0x4e4f534a) + js
        head += struct.pack('<II', len(binary), 0x004e4942) + binary
        Path(path).write_bytes(head)

    def test_negates_positions_normals_translations_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            glb = Path(tmp) / 'm.glb'
            self.build_glb(glb)
            from kicad_fusion.review.derived3d import _write_glb
            raw=glb.read_bytes();length=struct.unpack('<I',raw[12:16])[0]
            doc=json.loads(raw[20:20+length]);doc['nodes'][0]['rotation']=[0.5,0.5,0.5,0.5]
            _write_glb(glb,doc,raw[28+length:])
            result = mirror_gl_z(glb)
            self.assertEqual(result['accessors_negated'], 2)
            data = glb.read_bytes()
            ln = struct.unpack('<I', data[12:16])[0]
            doc = json.loads(data[20:20 + ln])
            bin_start = 20 + ln + 8
            pos = struct.unpack('<9f', data[bin_start:bin_start + 36])
            norm = struct.unpack('<9f', data[bin_start + 36:bin_start + 72])
            self.assertEqual([round(v, 6) for v in pos],
                             [10.0, 0.0, 5.0, 20.0, 0.0, -5.0, 30.0, 0.0, 0.0])
            self.assertEqual([round(v, 6) for v in norm],
                             [0.0, 0.0, 1.0, 0.0, 0.0, -1.0, 1.0, 0.0, 0.0])
            self.assertEqual(doc['accessors'][0]['min'], [0.01, 0.0, -0.005])
            self.assertEqual(doc['accessors'][0]['max'], [0.03, 0.0, 0.005])
            self.assertEqual(doc['nodes'][0]['translation'][2], 0.002)
            self.assertEqual(doc['nodes'][0]['rotation'], [-0.5,-0.5,0.5,0.5])
            # indices untouched
            ind = struct.unpack('<3I', data[bin_start + 72:bin_start + 84])
            self.assertEqual(list(ind), [0, 1, 2])


if __name__ == '__main__':
    unittest.main()
