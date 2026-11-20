"""The native keepout census and the walk that finds where a census changed.

On invented boards (``native_fixture.py``) and a temporary tree.  What is proved:

*The native census* names a restrict's layers by position in the board's own
stack, counts a package's restrict once per placing element and on the other
face for a mirrored one, and refuses a restrict it cannot resolve.  *The
command* reads a native board where it used to exit 2, and refuses to compare a
native board with a KiCad one vertex by vertex.  *The walk* orders by time, binds
every row to a hash, collapses identical bytes, lists only the changes, reports
what it could not read as not verified (exit 6), and writes nothing into the
tree.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from kicad_fusion.ir import inspect_design
from kicad_fusion.verify import keepout_history, keepouts

_SPEC = importlib.util.spec_from_file_location(
    'native_fixture', Path(__file__).resolve().parent / 'native_fixture.py')
fixture = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(fixture)

BOTH = '<circle x="0" y="0" radius="3" width="0" layer="41" restrictlayers="1,64"/>'
TOP = '<circle x="0" y="0" radius="3" width="0" layer="41" restrictlayers="1"/>'
VIA = '<circle x="0" y="0" radius="3" width="0" layer="43"/>'


def hole(*shapes):
    return ('<package name="HOLE">' + ''.join(shapes)
            + '<pad name="P" x="0" y="0" drill="3.3" diameter="3.3"/></package>')


def native(*shapes, elements=(('H1', 'HOLE', 5, 15, 'R0'),), plain=fixture.OUTLINE):
    return fixture.board(elements=list(elements), signals={}, packages=hole(*shapes),
                         plain=plain)


def kicad(zones=()):
    """A two-layer board with the rule areas asked for: ``(layers, denied rules)``."""
    body = []
    for index, (layers, denied) in enumerate(zones):
        allow = ' '.join('(%s %s)' % (rule, 'not_allowed' if rule in denied else 'allowed')
                         for rule in keepouts.RULES)
        scope = ' '.join('"%s"' % layer for layer in layers)
        body.append('(zone (layers %s) (uuid "00000000-0000-0000-0000-%012d") '
                    '(keepout %s) (polygon (pts (xy 0 0) (xy 2 0) (xy 2 2) (xy 0 2))))'
                    % (scope, index, allow))
    return ('(kicad_pcb (version 20260206) (generator "pcbnew") '
            '(layers (0 "F.Cu" signal) (2 "B.Cu" signal)) %s)' % ' '.join(body)
            ).encode('utf-8')


COPPER = ('tracks', 'vias', 'pads', 'copperpour')


def drawing(payload):
    return keepouts.fusion.parse_eagle(payload).find('drawing')


class NativeCensusTest(unittest.TestCase):

    def totals(self, payload):
        form, rows = keepouts.read_payload(payload)
        self.assertEqual(form, 'native')
        return keepouts.summary(rows)['totals']

    def test_layers_are_named_by_position_in_the_stack(self):
        self.assertEqual(self.totals(native(BOTH, TOP, VIA)), {
            'copper B.Cu+F.Cu': 1, 'copper F.Cu': 1,
            'via B.Cu+F.Cu+In1.Cu+In2.Cu': 1})

    def test_a_package_restrict_counts_once_per_placing_element(self):
        elements = (('H1', 'HOLE', 5, 15, 'R0'), ('H2', 'HOLE', 35, 15, 'R0'))
        self.assertEqual(self.totals(native(BOTH, elements=elements)),
                         {'copper B.Cu+F.Cu': 2})

    def test_a_mirrored_element_carries_its_restrict_to_the_other_face(self):
        elements = (('H1', 'HOLE', 5, 15, 'R0'), ('H2', 'HOLE', 35, 15, 'MR0'))
        self.assertEqual(self.totals(native(TOP, elements=elements)),
                         {'copper B.Cu': 1, 'copper F.Cu': 1})

    def test_board_level_shapes_are_counted_with_their_form(self):
        plain = (fixture.OUTLINE
                 + '<rectangle x1="1" y1="1" x2="3" y2="4" layer="41" restrictlayers="1,64"/>'
                 + '<wire x1="0" y1="0" x2="5" y2="0" width="0.2" layer="42"/>')
        _, rows = keepouts.read_payload(native(VIA, plain=plain))
        self.assertEqual(keepouts.forms(rows), {
            'board rectangle': 1, 'board wire': 1, 'package circle': 1})
        self.assertEqual(keepouts.summary(rows)['totals']['copper B.Cu'], 1)

    def test_an_unresolvable_restrict_is_refused_and_named(self):
        bad = '<circle x="0" y="0" radius="1" width="0" layer="41" restrictlayers="7"/>'
        with self.assertRaisesRegex(ValueError, 'not in the stack'):
            keepouts.read_payload(native(bad))

    def test_the_census_agrees_with_the_listing_it_is_built_on(self):
        payload = native(BOTH, TOP, VIA, elements=(
            ('H1', 'HOLE', 5, 15, 'R0'), ('H2', 'HOLE', 35, 15, 'MR90')))
        listed = inspect_design.restricts(drawing(payload))
        rows = keepouts.read_native(drawing(payload))
        self.assertEqual(len(rows), sum(len(row['instances']) for row in listed))

    def test_the_container_shapes_give_one_census(self):
        xml = native(BOTH, VIA)
        expected = self.totals(xml)
        self.assertEqual(self.totals(fixture.container('board', xml)), expected)
        self.assertEqual(self.totals(fixture.archive(None, xml)), expected)

    def test_an_input_without_a_board_is_refused_not_empty(self):
        with self.assertRaisesRegex(ValueError, 'no board'):
            keepouts.read_payload(fixture.container('schematic', fixture.schematic()))


class _Tree(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / 'project'
        self.root.mkdir()
        self.addCleanup(self._tmp.cleanup)
        self._clock = 1_700_000_000

    def put(self, name, payload):
        """Write a file; each call is one hour later than the one before."""
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        self._clock += 3600
        os.utime(path, (self._clock, self._clock))
        return path

    def run_main(self, module, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = module.main([str(a) for a in argv])
        return code, out.getvalue(), err.getvalue()

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.root.rglob('*') if p.is_file()}


class KeepoutsCommandTest(_Tree):

    def test_a_native_board_has_a_census_with_its_hash(self):
        payload = native(BOTH, VIA)
        code, out, _ = self.run_main(keepouts, self.put('b.brd', payload))
        report = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual((report['format'], report['sha256']),
                         ('native', hashlib.sha256(payload).hexdigest()))
        self.assertEqual(report['summary']['totals'],
                         {'copper B.Cu+F.Cu': 1, 'via B.Cu+F.Cu+In1.Cu+In2.Cu': 1})
        self.assertEqual(report['forms'], {'package circle': 2})

    def test_a_kicad_board_still_reads_as_before(self):
        code, out, _ = self.run_main(keepouts, self.put(
            'b.kicad_pcb', kicad([(('F.Cu', 'B.Cu'), COPPER)])))
        report = json.loads(out)
        self.assertEqual((code, report['format']), (0, 'kicad'))
        self.assertEqual(report['summary']['totals'], {'copper B.Cu+F.Cu': 1})

    def test_a_mixed_pair_is_not_compared_vertex_by_vertex(self):
        one = self.put('b.brd', native(BOTH))
        two = self.put('b.kicad_pcb', kicad([(('F.Cu', 'B.Cu'), COPPER)]))
        code, out, err = self.run_main(keepouts, one, '--against', two)
        self.assertEqual((code, out), (2, ''))
        self.assertIn('by census', err)


class HistoryTest(_Tree):

    def test_only_the_files_where_the_census_changes_are_listed(self):
        self.put('a/first.brd', native(BOTH, VIA))
        self.put('b/second.fbrd', fixture.container('board', native(BOTH, VIA, '<!-- edit -->')))
        self.put('c/third.brd', native(TOP, VIA))
        self.put('d/fourth.f3z', fixture.archive(fixture.schematic(), native(TOP, VIA)))
        report = keepout_history.history(self.root)
        self.assertEqual(report['boards_read'], 4)
        self.assertEqual([row['path'] for row in report['boards']],
                         ['a/first.brd', 'b/second.fbrd', 'c/third.brd', 'd/fourth.f3z'])
        self.assertEqual([row['changed_from_previous'] for row in report['boards']],
                         [None, False, True, False])
        self.assertEqual(report['baseline']['path'], 'a/first.brd')
        (change,) = report['changes']
        self.assertEqual((change['path'], change['previous_path']),
                         ('c/third.brd', 'b/second.fbrd'))
        self.assertEqual(change['delta'], {'copper B.Cu+F.Cu': [1, 0], 'copper F.Cu': [0, 1]})
        self.assertFalse(change['across_formats'])

    def test_the_same_total_on_other_layers_is_a_change(self):
        self.put('one.kicad_pcb', kicad([(('F.Cu', 'B.Cu'), COPPER)]))
        self.put('two.kicad_pcb', kicad([(('F.Cu',), COPPER)]))
        report = keepout_history.history(self.root)
        self.assertEqual([row['rule_areas'] for row in report['boards']], [1, 1])
        self.assertEqual(len(report['changes']), 1)

    def test_rows_carry_hashes_and_identical_bytes_are_one_row(self):
        payload = native(BOTH)
        self.put('new/copy.brd', payload)
        self.put('old/original.brd', payload)
        os.utime(self.root / 'old/original.brd', (1_600_000_000, 1_600_000_000))
        report = keepout_history.history(self.root)
        (row,) = report['boards']
        self.assertEqual(row['sha256'], hashlib.sha256(payload).hexdigest())
        self.assertEqual((row['path'], row['same_bytes']),
                         ('old/original.brd', ['new/copy.brd']))
        self.assertIn('not evidence', report['order_basis'])
        self.assertEqual(row['mtime'], '2020-09-13T12:26:40Z')

    def test_a_format_change_is_named_as_one(self):
        self.put('native.brd', native(BOTH))
        self.put('converted.kicad_pcb', kicad([(('F.Cu',), COPPER)]))
        (change,) = keepout_history.history(self.root)['changes']
        self.assertTrue(change['across_formats'])
        self.assertEqual((change['previous_format'], change['format']), ('native', 'kicad'))

    def test_what_cannot_be_read_is_not_verified_never_skipped(self):
        self.put('good.brd', native(BOTH))
        self.put('broken.kicad_pcb', b'(kicad_pcb (layers')
        self.put('noise.brd', b'\x00\x01 not a board')
        self.put('only-schematic.f3z', fixture.archive(fixture.schematic(), None))
        self.put('notes.txt', b'not a board file at all')
        code, out, _ = self.run_main(keepout_history, self.root)
        report = json.loads(out)
        self.assertEqual(code, 6)
        self.assertEqual(sorted(row['path'] for row in report['not_verified']),
                         ['broken.kicad_pcb', 'noise.brd'])
        self.assertTrue(all(row['reason'] and row['sha256'] for row in report['not_verified']))
        self.assertEqual([row['path'] for row in report['no_board']], ['only-schematic.f3z'])
        self.assertEqual(report['boards_read'], 1)

    def test_zip_members_are_read_only_when_asked_and_in_memory(self):
        self.put('live.brd', native(BOTH))
        packed = fixture.plain_zip([
            ('export/board.brd', native(TOP)),
            ('export/nested.f3z', fixture.archive(None, native(TOP, VIA))),
            ('export/readme.txt', b'text'),
            ('../escape.brd', native(BOTH)),
        ])
        self.put('backup.zip', packed)
        before = self.snapshot()
        without = keepout_history.history(self.root)
        self.assertEqual(without['boards_read'], 1)
        report = keepout_history.history(self.root, archives=True)
        self.assertEqual(sorted(row['path'] for row in report['boards']),
                         ['backup.zip!export/board.brd', 'backup.zip!export/nested.f3z',
                          'live.brd'])
        member = [row for row in report['boards'] if '!' in row['path']][0]
        self.assertEqual(member['mtime_source'], 'time recorded in the archive')
        self.assertEqual([row['path'] for row in report['not_verified']],
                         ['backup.zip!../escape.brd'])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(sorted(p.name for p in self.root.parent.iterdir()), ['project'])

    def test_exit_codes(self):
        self.put('one.brd', native(BOTH))
        self.assertEqual(self.run_main(keepout_history, self.root)[0], 0)
        self.put('two.brd', native(TOP))
        code, out, _ = self.run_main(keepout_history, self.root, '--changes-only')
        self.assertEqual(code, 5)
        self.assertNotIn('boards', json.loads(out))
        code, out, err = self.run_main(keepout_history, self.root / 'absent')
        self.assertEqual((code, out), (2, ''))
        self.assertIn('not a directory', err)

    def test_the_report_is_not_written_into_the_tree_it_describes(self):
        self.put('one.brd', native(BOTH))
        before = self.snapshot()
        code, _, err = self.run_main(keepout_history, self.root, '--out',
                                     self.root / 'report.json')
        self.assertEqual(code, 2)
        self.assertIn('inside the input directory', err)
        target = self.root.parent / 'report.json'
        code, out, _ = self.run_main(keepout_history, self.root, '--out', target)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(target.read_bytes().decode('utf-8'))['boards_read'], 1)
        self.assertEqual(self.snapshot(), before)


if __name__ == '__main__':
    unittest.main()
