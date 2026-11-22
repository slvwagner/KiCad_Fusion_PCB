"""Screenshot references cannot read outside the project inbox or hide changed bytes."""
import hashlib
from pathlib import Path
import tempfile
import unittest

from kicad_fusion.review.chat_images import image_type, resolve_images


class ImageReferences(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.inbox = self.root / 'inbox' / 'chat'
        self.inbox.mkdir(parents=True)
        self.path = self.inbox / 'screen.png'
        self.path.write_bytes(b'\x89PNG\r\n\x1a\n' + b'test')
        self.record = dict(path=str(self.path), sha256=hashlib.sha256(self.path.read_bytes()).hexdigest())

    def test_inbox_bytes_are_bound_to_reference(self):
        self.assertEqual(resolve_images(self.root, [self.record]), [self.path])
        self.path.write_bytes(b'\x89PNG\r\n\x1a\nchanged')
        with self.assertRaisesRegex(ValueError, 'changed'):
            resolve_images(self.root, [self.record])

    def test_outside_path_and_nonimage_are_refused(self):
        outside = self.root / 'private.png'
        outside.write_bytes(self.path.read_bytes())
        with self.assertRaises(ValueError):
            resolve_images(self.root, [dict(self.record, path=str(outside))])
        self.path.write_bytes(b'<svg onload="bad()"></svg>')
        self.record['sha256'] = hashlib.sha256(self.path.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, 'PNG'):
            resolve_images(self.root, [self.record])

    def test_limits_and_types(self):
        for bad in (None, 'path', [self.record] * 5, [{'path': str(self.path)}]):
            with self.assertRaises(ValueError):
                resolve_images(self.root, bad)
        for blob, expected in ((b'GIF89a', 'image/gif'), (b'\xff\xd8\xff', 'image/jpeg'),
                               (b'RIFFxxxxWEBP', 'image/webp'), (b'<html>', None)):
            self.assertEqual(image_type(blob), expected)


if __name__ == '__main__':
    unittest.main()
