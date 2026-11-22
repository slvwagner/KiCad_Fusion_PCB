"""What the engine does with a net class that lacks its schematic fields -- measured.

A converted sheet is exported by the engine itself and every wire and junction
of the sheet file is looked up in that export.  Three projects are compared:
the one the conversion writes, the same with the three schematic fields taken
out of its net class again (what the conversion wrote before), and that one
after ``schematic_defaults repair``.  The recorded defaults are re-read from the
project files the installation ships.  Skipped unless ``KFR_KICAD_ROOT`` is set.
"""

import collections
import json
import os
import tempfile
import unittest
from pathlib import Path

from kicad_fusion import schematic_defaults as sd
from kicad_fusion.emit import kicad_pcb, legacy_sch
from kicad_fusion.review import schematic
from kicad_fusion.review.schematic_workspace import sheet_index

from tests.test_kicad_pcb import EAGLE_BOARD

# Two resistors, two nets; the upper net has a branch that leaves it at a
# junction, so the converted sheet carries wires and a junction.
SOURCE = '''<eagle version="9.6.2"><drawing><schematic><libraries><library name="Passive">
<symbols><symbol name="R">
<wire x1="-2.54" y1="-0.889" x2="2.54" y2="-0.889" width="0.1524" layer="94"/>
<wire x1="2.54" y1="-0.889" x2="2.54" y2="0.889" width="0.1524" layer="94"/>
<wire x1="2.54" y1="0.889" x2="-2.54" y2="0.889" width="0.1524" layer="94"/>
<wire x1="-2.54" y1="0.889" x2="-2.54" y2="-0.889" width="0.1524" layer="94"/>
<pin name="1" x="-5.08" y="0" visible="off" length="short" direction="pas"/>
<pin name="2" x="5.08" y="0" visible="off" length="short" direction="pas" rot="R180"/>
<text x="0" y="2.54" size="1.778" layer="95" align="bottom-center">&gt;NAME</text>
<text x="0" y="-2.54" size="1.778" layer="96" align="top-center">&gt;VALUE</text>
</symbol></symbols><devicesets><deviceset name="R" prefix="R"><gates><gate name="G" symbol="R" x="0" y="0"/></gates>
<devices><device name="" package="P"><connects><connect gate="G" pin="1" pad="1"/><connect gate="G" pin="2" pad="2"/></connects></device></devices></deviceset></devicesets>
</library></libraries><parts><part name="R1" library="Passive" deviceset="R" device="" value="10k"/>
<part name="R2" library="Passive" deviceset="R" device="" value="20k"/></parts><sheets><sheet><plain/><instances>
<instance part="R1" gate="G" x="50.8" y="50.8" rot="R90"/>
<instance part="R2" gate="G" x="76.2" y="50.8" rot="R90"/>
</instances><nets><net name="HI"><segment><pinref part="R1" gate="G" pin="2"/><pinref part="R2" gate="G" pin="2"/>
<wire x1="50.8" y1="55.88" x2="63.5" y2="55.88" width="0.1524" layer="91"/>
<wire x1="63.5" y1="55.88" x2="76.2" y2="55.88" width="0.1524" layer="91"/>
<wire x1="63.5" y1="55.88" x2="63.5" y2="63.5" width="0.1524" layer="91"/>
<junction x="63.5" y="55.88"/></segment></net>
<net name="LO"><segment><pinref part="R1" gate="G" pin="1"/><pinref part="R2" gate="G" pin="1"/>
<wire x1="50.8" y1="45.72" x2="76.2" y2="45.72" width="0.1524" layer="91"/></segment></net></nets></sheet></sheets></schematic></drawing></eagle>'''


def _available():
    if not os.environ.get('KFR_KICAD_ROOT'):
        return False
    try:
        from kicad_fusion import env
        env.kicad_cli()
    except Exception:
        return False
    return True


@unittest.skipUnless(_available(), 'set KFR_KICAD_ROOT to export through the engine')
class ConvertedSheetTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.root = Path(cls._tmp.name).resolve()
        source = cls.root / 'source.sch'
        source.write_text(SOURCE, encoding='utf-8')
        board = cls.root / 'source.brd'
        board.write_text(EAGLE_BOARD, encoding='utf-8')
        cls.project = cls.root / 'project'
        legacy_sch.convert_schematic(source, cls.project, 'Fixture')
        cls.pro = cls.project / 'Fixture.kicad_pro'
        cls.unruled = cls.pro.read_bytes()        # as the schematic conversion alone leaves it
        kicad_pcb.apply_design_rules(cls.pro, board)
        cls.converted = cls.pro.read_bytes()

    def drawn(self, name):
        """Export every sheet of the project as it is now; return the wire-drawing summary."""
        from kicad_fusion import env
        out = self.root / name
        out.mkdir()
        result = env.run_hidden([str(env.kicad_cli()), 'sch', 'export', 'svg', '--output', str(out),
                                 str(self.project / 'Fixture.kicad_sch')], timeout=120,
                                kicad_config_home=self.root / 'profile', crash_dialogs_suppressed=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        plots = {p.stem: p for p in out.glob('*.svg')}
        rows = [dict(schematic.wire_drawing((self.project / row['source']).read_text(encoding='utf-8'),
                                            plots[row['plot_name']].read_text(encoding='utf-8')),
                     sheet=row['title'])
                for row in sheet_index(self.project / 'Fixture.kicad_sch', self.project)]
        return schematic.wire_drawing_summary(rows)

    def tearDown(self):
        self.pro.write_bytes(self.converted)

    def test_1_the_fixture_has_wires_and_a_junction_and_a_net_class(self):
        summary = self.drawn('fixture')
        self.assertGreaterEqual(summary['wires'], 4)
        self.assertGreaterEqual(summary['junctions'], 1)
        classes = json.loads(self.converted)['net_settings']['classes']
        self.assertTrue(classes)
        self.assertEqual(sd.check(self.pro)[0], 0)

    def test_2_the_converted_project_draws_every_wire_and_junction(self):
        summary = self.drawn('converted')
        self.assertEqual(summary['status'], 'passed', summary)
        self.assertEqual((summary['wires_drawn'], summary['junctions_drawn']),
                         (summary['wires'], summary['junctions']))

    def test_3_without_the_schematic_fields_the_engine_draws_no_wire(self):
        doc = json.loads(self.converted)
        for cls in doc['net_settings']['classes']:
            for key in sd.FIELDS:
                del cls[key]
        self.pro.write_text(json.dumps(doc, indent=2) + '\n', encoding='utf-8')
        summary = self.drawn('stripped')
        self.assertEqual(summary['status'], 'failed', summary)
        self.assertEqual((summary['wires_without_stroke'], summary['wires_drawn']),
                         (summary['wires'], 0))
        self.assertEqual(summary['junctions_degenerate'], summary['junctions'])
        # the repair command turns exactly that file into one the engine draws
        code, report = sd.repair(self.pro)
        self.assertEqual((code, len(report['added'])), (5, 3 * len(doc['net_settings']['classes'])))
        repaired = self.drawn('repaired')
        self.assertEqual((repaired['status'], repaired['wires_drawn'], repaired['junctions_drawn']),
                         ('passed', repaired['wires'], repaired['junctions']))

    def test_4_a_project_without_any_net_class_is_drawn_by_the_engine_s_own_default(self):
        self.assertNotIn('classes', json.loads(self.unruled).get('net_settings', {}))
        self.pro.write_bytes(self.unruled)
        self.assertEqual(self.drawn('unruled')['status'], 'passed')


@unittest.skipUnless(_available(), 'set KFR_KICAD_ROOT to read the installed project files')
class ShippedProjectFilesTests(unittest.TestCase):

    def test_the_recorded_defaults_are_what_the_shipped_project_files_carry(self):
        from kicad_fusion import env
        share = Path(env.kicad_root()) / 'share' / 'kicad'
        files = sorted(list((share / 'demos').rglob('*.kicad_pro'))
                       + list((share / 'template').rglob('*.kicad_pro')))
        self.assertGreater(len(files), 10, 'the installation ships project files')
        seen = collections.Counter()
        classes = 0
        for path in files:
            doc = json.loads(path.read_text(encoding='utf-8'))
            for cls in doc.get('net_settings', {}).get('classes', []):
                classes += 1
                seen[tuple(cls.get(key) for key in sd.FIELDS)] += 1
        recorded = tuple(sd.load()['values'][key] for key in sd.FIELDS)
        self.assertEqual(seen.most_common(1)[0][0], recorded, seen)
        self.assertGreaterEqual(seen[recorded] / classes, 0.95, seen)
        # the engine writes these fields into every class it saves: none lacks one
        self.assertFalse([key for key in seen if None in key], seen)


if __name__ == '__main__':
    unittest.main()
