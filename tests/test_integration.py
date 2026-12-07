"""End-to-end checks: local API and real FFmpeg output."""
import json
import io
import subprocess
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

from PIL import Image

from d1_psystem import server as studio_server
from d1_psystem import visuals
from d1_psystem.renderer import ffmpeg_available, render_video
from d1_psystem.storyboard import make_project


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.project=make_project("Granizo de prueba", "El granizo crece en la nube.\n\nLas corrientes ascendentes transportan pequeñas piedras de hielo.",12)

    def test_local_web_and_status(self):
        server=ThreadingHTTPServer(("127.0.0.1",0),studio_server.Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            base=f"http://127.0.0.1:{server.server_port}"
            with urlopen(base+"/api/system",timeout=5) as response:
                status=json.loads(response.read())
            self.assertEqual(status["mode"],"local")
            self.assertEqual(status["version"],"1.0")
            with urlopen(base,timeout=5) as response:
                content=response.read()
                self.assertIn(b"<title>D1-Psystem",content)
                self.assertIn(b"Borrar historial",content)
        finally:
            server.shutdown()
            server.server_close()

    def test_image_upload_preview_and_restore(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            project_folder=root/"projects"
            project_folder.mkdir()
            image_folder=root/"images"
            with patch.object(studio_server,"PROJECTS",project_folder), \
                 patch.object(studio_server,"IMAGES",image_folder), \
                 patch.object(visuals,"IMAGES_DIR",image_folder):
                studio_server.save_project(self.project)
                scene=self.project["scenes"][0]
                image=Image.new("RGB",(500,350),(13,209,61))
                bytes_io=io.BytesIO()
                image.save(bytes_io,"PNG")
                server=ThreadingHTTPServer(("127.0.0.1",0),studio_server.Handler)
                thread=threading.Thread(target=server.serve_forever,daemon=True)
                thread.start()
                try:
                    base=f"http://127.0.0.1:{server.server_port}"
                    req=Request(base+f'/api/scene/image/upload?id={self.project["id"]}&scene={scene["id"]}',
                                data=bytes_io.getvalue(),method="POST")
                    with urlopen(req,timeout=10) as response:
                        answer=json.loads(response.read())
                    filename=answer["project"]["scenes"][0]["image_file"]
                    self.assertTrue((image_folder/self.project["id"]/filename).exists())
                    self.assertEqual(answer["project"]["scenes"][0]["layout"],"full")
                    rendered=visuals.render_frame(answer["project"],.3,640,360)
                    self.assertTrue(all(abs(a-b)<=3 for a,b in zip(rendered.getpixel((210,190)),(13,209,61))))
                    self.assertTrue(all(abs(a-b)<=3 for a,b in zip(rendered.getpixel((30,30)),(13,209,61))))
                    if ffmpeg_available():
                        exported=root/"imagen_propia.mp4"
                        report=render_video(answer["project"],exported,width=640,height=360,fps=12,seconds=.5)
                        self.assertGreater(report["file_bytes"],1000)
                        frame_png=subprocess.check_output([
                            "ffmpeg","-hide_banner","-loglevel","error","-i",str(exported),
                            "-frames:v","1","-f","image2pipe","-vcodec","png","pipe:1",
                        ])
                        with Image.open(io.BytesIO(frame_png)) as frame:
                            sampled=frame.convert("RGB").getpixel((210,190))
                        self.assertTrue(all(abs(a-b)<25 for a,b in zip(sampled,(13,209,61))))

                    update=Request(base+"/api/project/update",
                        data=json.dumps({"id":self.project["id"],"scenes":answer["project"]["scenes"]}).encode(),
                        headers={"Content-Type":"application/json"},method="POST")
                    with urlopen(update,timeout=5) as response:
                        saved=json.loads(response.read())
                    self.assertEqual(saved["scenes"][0]["image_file"],filename)

                    remove=Request(base+"/api/scene/image/remove",
                        data=json.dumps({"id":self.project["id"],"scene":scene["id"]}).encode(),
                        headers={"Content-Type":"application/json"},method="POST")
                    with urlopen(remove,timeout=5) as response:
                        result=json.loads(response.read())
                    self.assertNotIn("image_file",result["project"]["scenes"][0])
                    self.assertEqual(result["project"]["scenes"][0]["layout"],"classic")
                    self.assertTrue((image_folder/self.project["id"]/filename).exists())
                    restored=visuals.render_frame(result["project"],.3,640,360).getpixel((210,190))
                    self.assertGreater(sum(abs(a-b) for a,b in zip(restored,(13,209,61))),25)
                finally:
                    server.shutdown()
                    server.server_close()

    def test_srt_upload_keeps_existing_scenes_and_images(self):
        srt=("1\n00:00:00,000 --> 00:00:04,000\nEl granizo crece en la nube.\n\n"
             "2\n00:00:04,000 --> 00:00:12,000\nLas corrientes ascendentes transportan pequeñas piedras de hielo.\n")
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory)
            with patch.object(studio_server,"PROJECTS",folder):
                self.project["scenes"][0]["image_file"]="imagen_importada.jpg"
                old_ids=[s["id"] for s in self.project["scenes"]]
                studio_server.save_project(self.project)
                server=ThreadingHTTPServer(("127.0.0.1",0),studio_server.Handler)
                thread=threading.Thread(target=server.serve_forever,daemon=True)
                thread.start()
                try:
                    req=Request(f'http://127.0.0.1:{server.server_port}/api/srt/upload?id={self.project["id"]}',
                                data=srt.encode(),method="POST")
                    with urlopen(req,timeout=5) as response:
                        result=json.loads(response.read())
                    self.assertEqual(result["project"]["timing_source"],"srt")
                    self.assertAlmostEqual(sum(s["duration"] for s in result["project"]["scenes"]),12,places=2)
                    self.assertEqual([s["id"] for s in result["project"]["scenes"]],old_ids)
                    self.assertEqual(result["project"]["scenes"][0]["image_file"],"imagen_importada.jpg")
                finally:
                    server.shutdown()
                    server.server_close()

    def test_delete_project_keeps_exported_video(self):
        with tempfile.TemporaryDirectory() as directory:
            projects=Path(directory)/"projects"
            exports=Path(directory)/"exports"
            projects.mkdir()
            exports.mkdir()
            exported=exports/"granizo_exportado.mp4"
            exported.write_bytes(b"video exportado que debe conservarse")
            with patch.object(studio_server,"PROJECTS",projects):
                studio_server.save_project(self.project)
                server=ThreadingHTTPServer(("127.0.0.1",0),studio_server.Handler)
                thread=threading.Thread(target=server.serve_forever,daemon=True)
                thread.start()
                try:
                    request=Request(f"http://127.0.0.1:{server.server_port}/api/project/delete",
                                    data=json.dumps({"id":self.project["id"]}).encode(),
                                    headers={"Content-Type":"application/json"},method="POST")
                    with urlopen(request,timeout=5) as response:
                        answer=json.loads(response.read())
                    self.assertTrue(answer["exports_preserved"])
                    self.assertFalse((projects/f'{self.project["id"]}.json').exists())
                    self.assertTrue(exported.exists())
                finally:
                    server.shutdown()
                    server.server_close()

    def test_clear_job_history_only_finished_and_failed(self):
        jobs=studio_server.RenderQueue()
        jobs.jobs={
            "done":{"project_id":"p1","status":"terminado"},
            "failed":{"project_id":"p2","status":"error"},
            "running":{"project_id":"p3","status":"renderizando"},
            "queued":{"project_id":"p4","status":"en cola"},
        }
        self.assertEqual(jobs.clear_history(),2)
        self.assertEqual(set(jobs.jobs),{"running","queued"})

    def test_cannot_delete_project_that_is_queued(self):
        with tempfile.TemporaryDirectory() as directory:
            projects=Path(directory)/"projects"
            projects.mkdir()
            with patch.object(studio_server,"PROJECTS",projects):
                studio_server.save_project(self.project)
                jobs=studio_server.RenderQueue()
                jobs.jobs={"in_progress":{"project_id":self.project["id"],"status":"en cola"}}
                with self.assertRaisesRegex(ValueError,"en cola"):
                    jobs.delete_project(self.project["id"])
                self.assertTrue((projects/f'{self.project["id"]}.json').exists())

    @unittest.skipUnless(ffmpeg_available(),"Requiere FFmpeg")
    def test_real_mp4_render(self):
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory)/"granizo.mp4"
            result=render_video(self.project,output,width=640,height=360,fps=12,seconds=2)
            self.assertGreater(result["file_bytes"],1000)
            self.assertTrue(output.is_file())
            probed=subprocess.check_output(["ffprobe","-v","error","-show_entries","stream=codec_name", "-of", "csv=p=0",str(output)],text=True)
            self.assertIn("h264",probed)

    @unittest.skipUnless(ffmpeg_available(),"Requiere FFmpeg")
    def test_mp4_with_imported_narration(self):
        with tempfile.TemporaryDirectory() as directory:
            source=Path(directory)/"narration.wav"
            output=Path(directory)/"documental.mp4"
            subprocess.run(["ffmpeg","-hide_banner","-loglevel","error","-f","lavfi",
                            "-i","sine=frequency=360:duration=2","-y",str(source)],check=True)
            result=render_video(self.project,output,width=640,height=360,fps=12,
                                seconds=2,audio_path=source)
            self.assertTrue(result["audio_included"])
            streams=subprocess.check_output(["ffprobe","-v","error","-show_entries",
                                             "stream=codec_name","-of","csv=p=0",str(output)],text=True)
            self.assertIn("h264",streams)
            self.assertIn("aac",streams)


if __name__=="__main__":
    unittest.main()
