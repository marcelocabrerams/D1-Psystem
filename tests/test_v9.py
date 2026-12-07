import unittest,json
from unittest.mock import patch,MagicMock
from d1_psystem.storyboard import make_project
from d1_psystem.smart_prompts import draft, generate, import_plan
from d1_psystem.scene_export import scene_plan_txt
class SmartTests(unittest.TestCase):
    def setUp(self):
        self.p=make_project('Tornado de Joplin','Las sirenas dejaron de sonar.\n\nLa alarma no significa que el peligro haya pasado.\n\nBusca refugio en un edificio resistente.',30)
    def test_draft(self):
        self.assertNotIn('hailstone',draft(self.p,0)); self.assertIn('sirenas',draft(self.p,0))
    def test_import_roundtrip(self):
        self.p['scenes'][0]['image_file']='example.png'; old=self.p['scenes'][0]['duration']; txt=scene_plan_txt(self.p); import_plan(self.p,txt); self.assertEqual(self.p['scenes'][0]['image_file'],'example.png'); self.assertEqual(self.p['scenes'][0]['duration'],old); self.assertEqual(self.p['scenes'][0]['prompt_source'],'importado')
        with self.assertRaises(ValueError): import_plan(self.p,txt.replace('Las sirenas','Las campanas',1))
    def test_mock_gemini(self):
        response={'candidates':[{'content':{'parts':[{'text':json.dumps([{'index':0,'title':'Sirena','brief':'A municipal warning siren stands above a residential street beneath an overcast sky, with houses in the background and a close foreground view of the metal siren structure.'}])}]}}]}
        stream=MagicMock(); stream.__enter__.return_value.read.return_value=json.dumps(response)
        with patch('urllib.request.urlopen',return_value=stream) as call:
            self.assertEqual(generate(self.p,[0],'fake','gemini-test')[0]['prompt_source'],'gemini')
        request=call.call_args.args[0]
        payload=json.loads(request.data)
        instruction=payload['contents'][0]['parts'][0]['text']
        self.assertNotIn('"script":',instruction)
        self.assertNotIn('fake',instruction)
        self.assertEqual(request.get_header('X-goog-api-key'),'fake')
    def test_150(self):
        p=make_project('Terremoto',' '.join(['La tierra se mueve lentamente bajo la superficie.']*160),900,scene_count=150); self.assertEqual(len(p['scenes']),150)
