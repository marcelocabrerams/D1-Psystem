"""Regression coverage for the 0.5 audio + Flow handoff fixes."""

import json
import math
import struct
import tempfile
import threading
import unittest
import wave
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from d1_psystem import server
from d1_psystem.scene_export import scene_plan_txt, scene_prompt
from d1_psystem.storyboard import make_project, total_duration
from d1_psystem.subtitles import retime_existing_scenes
from d1_psystem.timing import align_scenes_to_pauses, detect_pauses
from d1_psystem.renderer import ffmpeg_available


class AudioFlowTests(unittest.TestCase):
    @unittest.skipUnless(ffmpeg_available(),"Requiere FFmpeg")
    def test_public_example_opens_without_private_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            project_folder=root/"projects"
            audio_folder=root/"audio"
            image_folder=root/"images"
            for folder in (project_folder,audio_folder,image_folder):
                folder.mkdir()
            with patch.object(server,"PROJECTS",project_folder),patch.object(server,"AUDIO",audio_folder),patch.object(server,"IMAGES",image_folder):
                http=ThreadingHTTPServer(("127.0.0.1",0),server.Handler)
                thread=threading.Thread(target=http.serve_forever,daemon=True)
                thread.start()
                try:
                    req=Request(f"http://127.0.0.1:{http.server_port}/api/example",
                        data=b"{}",headers={"Content-Type":"application/json"},method="POST")
                    with urlopen(req,timeout=15) as response:
                        project=json.loads(response.read())["project"]
                    self.assertGreaterEqual(len(project["scenes"]),3)
                    self.assertEqual(project.get("timing_source", "estimado"),"estimado")
                    self.assertFalse(project.get("audio_file"))
                    self.assertAlmostEqual(total_duration(project),24,places=1)
                    self.assertFalse((audio_folder/f'{project["id"]}.mp3').exists())
                    pictures=[s for s in project["scenes"] if s.get("image_file")]
                    self.assertEqual(len(pictures),0)
                    self.assertTrue(all((image_folder/project["id"]/s["image_file"]).is_file() for s in pictures))
                finally:
                    http.shutdown()
                    http.server_close()

    def test_txt_handoff_has_scene_numbers_and_visual_prompts(self):
        p=make_project("Granizo gigante", "El 23 de julio de 2010, una tormenta dejó caer sobre Vivian, en Dakota del Sur.\n\nMírala junto a una mano.",20)
        output=scene_plan_txt(p)
        self.assertIn("D1_001.png",output)
        self.assertIn("ESCENA 001",output)
        self.assertIn("PROMPT PARA FLOW",output)
        self.assertIn("Vivian",scene_prompt(p["scenes"][0]))
        self.assertIn("ESTIMADO",output)

    def test_srt_mismatch_preserves_all_original_content(self):
        p=make_project("Granizo", "El granizo crece en las nubes.\n\nLas gotas se congelan.",20)
        p["scenes"][0]["image_file"]="my_original.jpg"
        before=json.dumps(p,sort_keys=True)
        with self.assertRaisesRegex(ValueError,"no coincide"):
            retime_existing_scenes(p,"1\n00:00:00,000 --> 00:00:12,000\nUna receta de pizza y tomates frescos.\n")
        self.assertEqual(before,json.dumps(p,sort_keys=True))

    def test_audio_stream_supports_range_and_txt_download(self):
        p=make_project("Audio test", "Una tormenta muy grande.\n\nEmpieza el granizo en el suelo.",10)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            project_folder=root/"projects"
            audio_folder=root/"audio"
            project_folder.mkdir()
            audio_folder.mkdir()
            p["audio_file"]=".mp3"
            source=b"ID3"+bytes(range(256))*10
            (audio_folder/f'{p["id"]}.mp3').write_bytes(source)
            with patch.object(server,"PROJECTS",project_folder),patch.object(server,"AUDIO",audio_folder):
                server.save_project(p)
                http=ThreadingHTTPServer(("127.0.0.1",0),server.Handler)
                worker=threading.Thread(target=http.serve_forever,daemon=True)
                worker.start()
                try:
                    base=f"http://127.0.0.1:{http.server_port}"
                    req=Request(base+f'/api/audio?id={p["id"]}',headers={"Range":"bytes=10-39"})
                    with urlopen(req,timeout=5) as response:
                        self.assertEqual(response.status,206)
                        self.assertEqual(response.headers.get("Content-Range"),f"bytes 10-39/{len(source)}")
                        self.assertEqual(response.read(),source[10:40])
                    with urlopen(base+f'/api/project/scenes.txt?id={p["id"]}',timeout=5) as response:
                        self.assertIn("attachment",response.headers.get("Content-Disposition",""))
                        exported=response.read().decode("utf-8-sig")
                    self.assertIn("D1_001.png",exported)
                finally:
                    http.shutdown()
                    http.server_close()

    @unittest.skipUnless(ffmpeg_available(),"Requiere FFmpeg")
    def test_real_pause_detection_preserves_scene_ids(self):
        p=make_project("Voz", "Primero habla el narrador.\n\n[PAUSA DE SEIS SEGUNDOS SIN NARRACIÓN]\n\nEl narrador vuelve a hablar.",12)
        # This specific 3-second synthetic pause is used solely to check detection.
        silence_scene=next(s for s in p["scenes"] if s["speaker"]=="silencio")
        silence_scene["duration"]=3
        p["scenes"][0]["duration"]=2.5
        p["scenes"][-1]["duration"]=2.5
        identifiers=[s["id"] for s in p["scenes"]]
        with tempfile.TemporaryDirectory() as tmp:
            track=Path(tmp)/"narrator.wav"
            with wave.open(str(track),"wb") as handle:
                handle.setnchannels(1);handle.setsampwidth(2);handle.setframerate(8000)
                for i in range(8*8000):
                    sample=0 if 2<=i/8000<5 else int(8000*math.sin(i*2*math.pi*440/8000))
                    handle.writeframesraw(struct.pack("<h",sample))
            pauses=detect_pauses(track)
            self.assertTrue(any(2<=b-a<=3.3 for a,b in pauses))
            report=align_scenes_to_pauses(p,pauses,8)
        self.assertEqual(report["intentional_pauses"],1)
        self.assertEqual(identifiers,[s["id"] for s in p["scenes"]])
        self.assertAlmostEqual(total_duration(p),8,places=2)


if __name__=="__main__":
    unittest.main()
