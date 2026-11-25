"""A board container made from a template must not keep the template's link to its 3D design."""
import struct
import unittest

from kicad_fusion.emit.kicad_to_fusion import drop_3d_link


def text(s):
    return struct.pack('<I', len(s)) + s.encode('utf-16-le')


def uid(n):
    return text(('%08d' % n) + '-0000-4000-8000-000000000000')


def manifest(link):
    head = struct.pack('<I', 7) + b'3-2-0-0' + text('Board') + struct.pack('<I', 1) + struct.pack('<I', 2) + uid(1) + uid(2)
    tail = uid(9) + struct.pack('<I', 1) + text('PCB Document Asset') + b'\x00' * 6 + text('Example') + text('urn:example:board')
    if not link:
        return head + b'\x00' + tail
    block = (b'\x01' + struct.pack('<I', 1) + uid(3) + text('C:/cache/_Example.0000.f3d') + struct.pack('<II', 2, 4)
             + struct.pack('<Q', 1) + struct.pack('<I', 2) + text('ElectronLink') + text('LinkToPCB3DDocument')
             + text('URL') + text('urn:example:3d'))
    return head + block + tail


class DropLink(unittest.TestCase):
    def test_link_block_becomes_the_no_link_form(self):
        out, dropped = drop_3d_link(manifest(True))
        self.assertTrue(dropped)
        self.assertEqual(out, manifest(False))

    def test_manifest_without_link_is_unchanged(self):
        self.assertEqual(drop_3d_link(manifest(False)), (manifest(False), False))

    def test_unrecognised_layout_is_refused(self):
        broken = manifest(True).replace(text('PCB Document Asset'), text('Other Asset'))
        with self.assertRaises(ValueError):
            drop_3d_link(broken)


if __name__ == '__main__':
    unittest.main()
