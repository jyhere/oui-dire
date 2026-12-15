# Qui parle ?

Petit outil pour Linux (testé sur Linux Mint 22 / Cinnamon) qui signale, quand on travaille
au casque, que quelqu'un est en train de parler autour de soi.

- Écoute en continu le **micro intégré du portable** (pas celui du casque).
- Affiche une **bordure lumineuse** sur le pourtour de chaque écran tant qu'une voix est détectée.
- En option, **relaie la voix captée dans le casque**, amplifiée automatiquement.
- En option, ne s'active **que lorsqu'un lecteur multimédia est en lecture** (YouTube Music, Spotify, VLC…).

La détection de voix est faite en local par [Silero VAD](https://github.com/snakers4/silero-vad) :
rien n'est enregistré ni envoyé où que ce soit.

## Installation

Prérequis : PipeWire (ou PulseAudio) avec `parec`, `pacat` et `pactl`, Python 3 avec GTK 3
et XApp (présents d'origine sur Linux Mint), numpy.

```bash
git clone https://github.com/jyhere/qui-parle.git
cd qui-parle
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python qui_parle.py
```

## Utilisation

Une icône micro apparaît dans la barre des tâches.

- **Clic gauche** : pause / reprise (en pause, le micro est libéré).
- **Clic droit** : activation automatique, mode (signal seul ou signal + relais dans le casque),
  sensibilité, volume des voix relayées, quitter.

Les réglages sont enregistrés dans `~/.config/qui-parle/config.json`. On peut y changer aussi
la couleur (`color`), l'épaisseur (`thickness`) et le délai d'extinction (`release_s`) de la
bordure, ou forcer un micro précis (`source`, nom donné par `pactl list short sources`).

Pour voir le score de voix en direct : `QUI_PARLE_DEBUG=1 .venv/bin/python qui_parle.py`

## Limites

- Votre propre voix déclenche aussi le signal : mettre en pause pendant les appels.
- Le relais est coupé quand la sortie audio est le haut-parleur, pour éviter l'effet Larsen.

## Tests

```bash
python3 -m unittest
```

## Crédits

`silero_vad.onnx` est le modèle [Silero VAD](https://github.com/snakers4/silero-vad),
© Silero Team, distribué sous licence MIT.
