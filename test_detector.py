import unittest

from detector import Detector


class DetectorTest(unittest.TestCase):
    def test_bruit_bref_ne_declenche_pas(self):
        d = Detector()
        # frappe clavier : 3 trames « voisées » isolées
        results = [d.feed(v) for v in [1, 1, 1] + [0] * 20]
        self.assertFalse(d.active)
        self.assertNotIn(True, results)

    def test_parole_soutenue_declenche(self):
        d = Detector(window=10, on_count=7)
        results = [d.feed(1) for _ in range(7)]
        self.assertEqual(results[-1], True)
        self.assertEqual(results[:-1], [None] * 6)
        self.assertTrue(d.active)

    def test_parole_avec_trous_declenche(self):
        d = Detector(window=10, on_count=7)
        for v in [1, 1, 0, 1, 1, 1, 0, 1, 1]:
            d.feed(v)
        self.assertTrue(d.active)

    def test_reste_actif_pendant_les_pauses_courtes(self):
        d = Detector(release_s=1.5)
        for _ in range(10):
            d.feed(1)
        for _ in range(30):  # 0,9 s de silence
            d.feed(0)
        self.assertTrue(d.active)

    def test_relache_apres_le_delai(self):
        d = Detector(release_s=1.5)
        for _ in range(10):
            d.feed(1)
        results = [d.feed(0) for _ in range(d.release_frames)]
        self.assertEqual(results[-1], False)
        self.assertFalse(d.active)
        # et il faut de nouveau une parole soutenue pour redéclencher
        self.assertIsNone(d.feed(1))

    def test_reset(self):
        d = Detector()
        for _ in range(10):
            d.feed(1)
        d.reset()
        self.assertFalse(d.active)
        self.assertIsNone(d.feed(1))


if __name__ == "__main__":
    unittest.main()
