import unittest

from d1_psystem.storyboard import infer_visual, make_project, scene_at, split_cues, total_duration
from d1_psystem.visuals import render_frame


SCRIPT = """El 23 de julio de 2010 cayó una piedra de granizo enorme en Vivian.

El aire de la nube sube por corrientes ascendentes y transporta gotas de agua.

personaje: ¡Es un truco de congelación bajo cero!

La gravedad finalmente hace que el granizo caiga al suelo."""


class StoryboardTests(unittest.TestCase):
    def setUp(self):
        self.project = make_project("Granizo gigante", SCRIPT, 60)

    def test_duration_and_last_frame(self):
        self.assertAlmostEqual(total_duration(self.project),60,places=2)
        self.assertEqual(scene_at(self.project,999)[2],len(self.project["scenes"])-1)

    def test_voice_and_visual_type(self):
        self.assertTrue(any(s["speaker"]=="personaje" and s["visual"]=="personaje" for s in self.project["scenes"]))
        self.assertEqual(infer_visual("corrientes ascendentes"),"updraft")
        self.assertTrue(all(s["duration"]>0 for s in self.project["scenes"]))

    def test_image_matching_beats_summer_keyword(self):
        self.assertEqual(infer_visual("Mírala junto a una mano. La fabricó la atmósfera en verano."),"hand")
        self.assertEqual(infer_visual("La supercelda tiene una corriente giratoria."),"supercell")
        self.assertEqual(infer_visual("Sus formas son irregulares."),"shapes")

    def test_six_second_pause_is_reserved(self):
        p=make_project("Prueba con pausa", "¿Puede caer granizo en verano?\n\n[PAUSA DE SEIS SEGUNDOS SIN NARRACIÓN]\n\nSí, puede caer.",30)
        self.assertAlmostEqual(total_duration(p),30,places=2)
        pauses=[s for s in p["scenes"] if s["speaker"]=="silencio"]
        self.assertEqual(len(pauses),1)
        self.assertEqual(pauses[0]["duration"],6)

    def test_render_frame(self):
        img=render_frame(self.project,1,640,360)
        self.assertEqual(img.size,(640,360))
        self.assertEqual(img.mode,"RGB")
        self.assertNotEqual(img.getpixel((12,12)),img.getpixel((202,240)))
        self.assertEqual(img.getpixel((30,335)),(249,251,252))

    def test_guards(self):
        with self.assertRaises(ValueError):
            make_project("",SCRIPT,60)
        with self.assertRaises(ValueError):
            make_project("Video","",60)
        with self.assertRaises(ValueError):
            make_project("Video",SCRIPT,7200)

    def test_split_no_empty_marker(self):
        cues=split_cues("NARRADOR:\n\nHola, bienvenida.\n\nPERSONAJE:\n\n¡Hola!")
        self.assertEqual(cues[-1][0],"personaje")


if __name__=="__main__":
    unittest.main()
