"""Which ground-truth revision a Fusion design was exported from.

A returned Fusion file is read back against the review's current export; if the owner returns
a file made from an older export, its unchanged parts carry the older state and would quietly
undo newer accepted work (GT2: a synthetic return changing NEW back to OLD was accepted).

So every export carries its ground-truth revision id as a global design attribute
(``ANCESTRY_ATTRIBUTE``, written into both the schematic and the board), and the read-back
compares the returned file's id with the current export's:

- the same id: the return is a descendant of the current export;
- another id: a stale return -- refused, it needs reconciliation, not automatic application;
- no id (an export made before this, or a design whose attribute was removed): ``not_verified``,
  reported as such.

**Not verified in Fusion:** that Fusion keeps a design's global attributes through an edit and
save is expected from the EAGLE format, but no native round trip has checked it yet.
"""
import xml.etree.ElementTree as ET

ANCESTRY_ATTRIBUTE = 'KFR_GROUND_TRUTH'

# where <attributes> sits among the children of <schematic> and <board> (EAGLE DTD order)
_BEFORE = {'schematic': ('variantdefs', 'classes', 'modules', 'groups', 'parts', 'sheets', 'errors'),
           'board': ('variantdefs', 'classes', 'designrules', 'autorouter', 'elements', 'signals', 'errors')}


def stamp(document, revision_id):
    """Write ``revision_id`` as the design's ancestry attribute (``document``: the eagle root)."""
    for tag in ('schematic', 'board'):
        body = document.find('drawing/' + tag)
        if body is None:
            continue
        holder = body.find('attributes')
        if holder is None:
            holder = ET.Element('attributes')
            children = list(body)
            at = next((i for i, c in enumerate(children) if c.tag in _BEFORE[tag]), len(children))
            body.insert(at, holder)
        for old in [a for a in holder.findall('attribute') if a.get('name') == ANCESTRY_ATTRIBUTE]:
            holder.remove(old)
        ET.SubElement(holder, 'attribute', name=ANCESTRY_ATTRIBUTE, value=str(revision_id))


def read(document):
    """The ancestry id a design carries, ``None`` when it carries none; two different ids in one
    design are refused."""
    found = {a.get('value') for tag in ('schematic', 'board')
             for a in document.findall('drawing/%s/attributes/attribute' % tag)
             if a.get('name') == ANCESTRY_ATTRIBUTE}
    if len(found) > 1:
        raise ValueError('The design names two ground-truth revisions: ' + ', '.join(sorted(found)))
    return next(iter(found), None)


def check(returned, exported):
    """``{'status': 'descendant' | 'not_verified', ...}`` for a return against the current export
    (both: ``documents()`` dicts with ``sch``/``brd``); a stale return raises."""
    ids = {}
    for label, docs in (('returned', returned), ('exported', exported)):
        values = {read(docs[k]) for k in ('sch', 'brd') if docs.get(k) is not None} - {None}
        if len(values) > 1:
            raise ValueError('The %s design names two ground-truth revisions' % label)
        ids[label] = next(iter(values), None)
    if ids['returned'] is None or ids['exported'] is None:
        missing = [k for k, v in ids.items() if v is None]
        return dict(status='not_verified', reason='no ancestry id in the %s design' % ' and '.join(missing), **ids)
    if ids['returned'] != ids['exported']:
        raise ValueError('The returned design was exported from ground-truth revision %s, the current export is %s: '
                         'a stale return needs reconciliation, it is not applied' % (ids['returned'], ids['exported']))
    return dict(status='descendant', **ids)
