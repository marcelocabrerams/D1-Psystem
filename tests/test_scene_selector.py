"""Regression tests for the optional D1-Psystem 6 scene selector."""

import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

from d1_psystem import server
from d1_psystem.storyboard import make_project, split_cues, total_duration


SCRIPT = (
    "NARRADOR\n\n"
    + "\n\n".join(
        f"En el capítulo {i} observamos la Tierra mientras las placas tectónicas se "
        "desplazan lentamente debajo de las montañas y producen vibraciones medibles."
        for i in range(1, 111)
    )
    + "\n\nPERSONAJE\n\nEspera, ¿cómo se mueve una placa debajo de otra sin que podamos verla?"
    + "\n\nNARRADOR\n\nLa explicación continúa con la ciencia de las ondas sísmicas y sus efectos."
)


class SceneSelectorTests(unittest.TestCase):
    def test_requested_scenes_keep_all_words_speakers_and_duration(self):
        original = split_cues(SCRIPT)
        original_words = [word for speaker, text in original if speaker != "silencio" for word in text.split()]
        for count in (72, 90, 100, 120):
            with self.subTest(count=count):
                project = make_project("Terremoto en Perú", SCRIPT, 840, scene_count=count)
                self.assertEqual(len(project["scenes"]), count)
                self.assertAlmostEqual(total_duration(project), 840, places=2)
                final_words = [word for scene in project["scenes"] if scene["speaker"] != "silencio"
                               for word in scene["text"].split()]
                self.assertEqual(final_words, original_words)
                self.assertEqual(
                    [scene["speaker"] for scene in project["scenes"] if "Espera, ¿cómo" in scene["text"]],
                    ["personaje"],
                )

    def test_automatic_mode_and_short_script_unchanged(self):
        script = "Primera escena de introducción.\n\nOtra escena breve."
        original = make_project("Prueba", script, 30)
        automatic = make_project("Prueba", script, 30, scene_count=None)
        self.assertEqual(
            [(scene["text"], scene["speaker"], scene["duration"]) for scene in original["scenes"]],
            [(scene["text"], scene["speaker"], scene["duration"]) for scene in automatic["scenes"]],
        )
        with self.assertRaisesRegex(ValueError, "demasiado corto"):
            make_project("Prueba", script, 30, scene_count=120)

    def test_scene_count_request_through_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(server, "PROJECTS", Path(tmp)):
                http = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
                thread = threading.Thread(target=http.serve_forever, daemon=True)
                thread.start()
                try:
                    request = Request(
                        f"http://127.0.0.1:{http.server_port}/api/project/new",
                        data=json.dumps({"title": "Terremoto", "script": SCRIPT,
                                         "duration_seconds": 840, "scene_count": 120}).encode(),
                        headers={"Content-Type": "application/json"}, method="POST",
                    )
                    with urlopen(request, timeout=10) as response:
                        project = json.load(response)
                    self.assertEqual(len(project["scenes"]), 120)
                    self.assertTrue((Path(tmp) / f"{project['id']}.json").is_file())
                finally:
                    http.shutdown()
                    http.server_close()


if __name__ == "__main__":
    unittest.main()
