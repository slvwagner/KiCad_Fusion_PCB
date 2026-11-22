"""Validate project-inbox image references before passing them to a chat provider.

Browser paths are never authority: resolve beneath the inbox, check the exact
uploaded bytes by SHA256, and recognize raster signatures rather than extensions.
No external image URL or arbitrary local file becomes provider input here.
"""
import hashlib
from pathlib import Path


def image_type(blob):
    """Return the supported raster MIME type, or None for a non-image file."""
    if blob.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if blob.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if blob[:6] in (b'GIF87a', b'GIF89a'):
        return 'image/gif'
    if blob[:4] == b'RIFF' and blob[8:12] == b'WEBP':
        return 'image/webp'
    return None


def resolve_images(root, records):
    """Return verified paths for at most four previously uploaded screenshots."""
    if not isinstance(records, list) or len(records) > 4:
        raise ValueError('Attach at most four screenshots per message')
    inbox = (Path(root).resolve() / 'inbox' / 'chat').resolve()
    inbox.relative_to(Path(root).resolve())
    paths = []
    for record in records:
        if not isinstance(record, dict) or set(record) != {'path', 'sha256'}:
            raise ValueError('Invalid screenshot reference')
        if not isinstance(record['path'], str) or not isinstance(record['sha256'], str):
            raise ValueError('Invalid screenshot reference')
        path = Path(record['path']).resolve()
        path.relative_to(inbox)
        if not path.is_file() or not 0 < path.stat().st_size <= 8 * 1024 * 1024:
            raise ValueError('Screenshot is missing or larger than 8 MB')
        blob = path.read_bytes()
        if hashlib.sha256(blob).hexdigest() != record['sha256']:
            raise ValueError('Screenshot changed since upload; attach it again')
        if image_type(blob) is None:
            raise ValueError('Screenshot must be PNG, JPEG, GIF or WebP')
        if path not in paths:
            paths.append(path)
    return paths
