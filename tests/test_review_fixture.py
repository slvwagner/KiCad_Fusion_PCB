"""Complete fixture staging must retain nested assets and refuse stale identities."""
import json
import tempfile
import unittest
from pathlib import Path
from kicad_fusion.review.fixture import stage,sha
from kicad_fusion.review.page import _downloads_html

class FixtureTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.source=self.root/'source';self.source.mkdir()
        (self.source/'asset').mkdir();(self.source/'asset/model.glb').write_bytes(b'model')
        record={'path':'model.glb','sha256':sha(self.source/'asset/model.glb')}
        (self.source/'asset/views.json').write_text(json.dumps({'model':record}))
        (self.source/'policy.json').write_text(json.dumps({'downloads':['views']}))
        contract={'review_id':'old','scope':'fixture','inputs':{'views':{'path':'asset/views.json','sha256':sha(self.source/'asset/views.json')}},'policy':{'path':'policy.json','sha256':sha(self.source/'policy.json')}}
        (self.source/'review-source.json').write_text(json.dumps(contract))
        self.config={'source_root':str(self.source),'target_root':str(self.root/'target'),'review_id':'new'}
    def test_nested_document_relative_model_and_source_unchanged(self):
        before=sha(self.source/'review-source.json');out=stage(self.config)
        self.assertEqual((out.parent/'asset/model.glb').read_bytes(),b'model')
        self.assertEqual(sha(self.source/'review-source.json'),before)
        self.assertEqual(json.loads(out.read_text())['review_id'],'new')
        self.assertFalse((out.parent/'.tools/review/tasks.sqlite3').exists())
        with self.assertRaises(FileExistsError):stage(self.config)
    def test_stale_dependency_refused(self):
        (self.source/'asset/model.glb').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'Missing or changed'):stage(self.config)
        self.assertFalse((self.root/'target/review-source.json').exists())
    def test_escaping_dependency_refused(self):
        out=self.root/'outside';out.write_bytes(b'outside')
        doc=self.source/'asset/views.json';doc.write_text(json.dumps({'model':{'path':'../../outside','sha256':sha(out)}}))
        contract=json.loads((self.source/'review-source.json').read_text());contract['inputs']['views']['sha256']=sha(doc)
        (self.source/'review-source.json').write_text(json.dumps(contract))
        with self.assertRaises(ValueError):stage(self.config)
    def test_required_review_assets_fail_before_staging(self):
        self.config['required_roles']=['kicad_package']
        with self.assertRaisesRegex(ValueError,'Missing required'):stage(self.config)
        self.assertFalse((self.root/'target').exists())
    def test_source_cannot_be_output(self):
        self.config['target_root']=str(self.source/'nested')
        with self.assertRaises(ValueError):stage(self.config)

class DownloadGroupingTests(unittest.TestCase):
    def test_native_models_and_original_sources_have_distinct_labels(self):
        rows=[{'role':role,'name':name,'href':name,'sha256':'a'*64} for role,name in [('board','board.kicad_pcb'),('model_glb','model.glb'),('fusion_source_archive','source.f3z')]]
        html=_downloads_html(rows)
        self.assertIn('Design files',html);self.assertIn('3D models',html)
        self.assertIn('Original source files',html);self.assertNotIn('<h2>Fusion files</h2>',html)
        self.assertEqual(html.count('data-sha256='),3)
