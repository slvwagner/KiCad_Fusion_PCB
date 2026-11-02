"""The secondary findings table uses the registered queue and current revisions."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which('node'), 'Node required for the rendered JavaScript contract')
class SecondaryTableTests(unittest.TestCase):
    def template(self):
        return (Path(__file__).parents[1]/'src/kicad_fusion/review/assets/release_review.html').read_text(encoding='utf-8')

    def run_js(self, script):
        result=subprocess.run(['node','-e',script],capture_output=True,text=True,
                              creationflags=0x08000000 if __import__('os').name=='nt' else 0)
        self.assertEqual(result.returncode,0,result.stderr)
        return result.stdout.strip()

    def test_source_report_identity_is_not_used_as_a_task_queue(self):
        text=self.template();code=text[text.index('function findings_table('):text.index('async function task(')]
        script="const D={findings_review:{review_id:'merged'}},esc=s=>s,pill=s=>s;"+code+"console.log(findings_table({review_id:'source',findings:[{id:'f',title:'Finding',status:'open'}]},0));"
        html=self.run_js(script)
        self.assertEqual(re.findall(r'data-review="([^"]+)"',html),['merged'])
        self.assertIn('source',html)  # source identity remains visible as evidence.

    def test_secondary_assignment_uses_latest_revision(self):
        text=self.template();code=text[text.index('async function task('):text.index('async function ask_review(')]
        script="""let sent; const fetch=async (url,options)=>options?(sent=JSON.parse(options.body),{ok:true}):{json:async()=>({csrf_token:'token',tasks:[{id:'f',revision:7}]})};"""+code+"task('merged','f','ai').then(()=>console.log(JSON.stringify(sent)));"
        result=json.loads(self.run_js(script))
        self.assertEqual(result['review_id'],'merged')
        self.assertEqual(result['expected_revision'],7)
