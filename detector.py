"""Logique de décision « quelqu'un parle » à partir d'une suite de trames voisées ou non.

Volontairement sans dépendance audio ni graphique, pour être testable seule.
"""
from collections import deque

FRAME_MS = 32  # Silero VAD travaille par blocs de 512 échantillons à 16 kHz


class Detector:
    """Lisse les décisions trame par trame pour éviter les faux départs et le clignotement.

    - déclenchement : au moins `on_count` trames voisées parmi les `window` dernières ;
    - relâchement : `release_s` secondes sans trame voisée.
    """

    def __init__(self, window=10, on_count=7, release_s=1.5):
        self.on_count = on_count
        self.release_frames = max(1, round(release_s * 1000 / FRAME_MS))
        self.history = deque(maxlen=window)
        self.silent = 0
        self.active = False

    def reset(self):
        self.history.clear()
        self.silent = 0
        self.active = False

    def feed(self, voiced):
        """Ajoute une trame ; renvoie True/False si l'état vient de changer, sinon None."""
        self.history.append(bool(voiced))
        self.silent = 0 if voiced else self.silent + 1
        if not self.active and sum(self.history) >= self.on_count:
            self.active = True
            return True
        if self.active and self.silent >= self.release_frames:
            self.active = False
            self.history.clear()
            return False
        return None
