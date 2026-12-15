# Ouï-dire

Mon idée était d'avoir un petit outil me permettant d'être alerte sur ce qui est dit dans le bureau quand je suis en train de travailler en écoutant de la musique au casque. Ce petit outil pour Linux (testé sur Linux Mint 22 / Cinnamon) signale que quelqu'un est en train de parler autour de soi.

- Écoute en continu le **micro intégré du portable** (pas celui du casque).
- Affiche une **bordure lumineuse** sur le pourtour de chaque écran tant qu'une voix est détectée.
- En option, **relaie la voix captée dans le casque**, amplifiée automatiquement.
- En option, ne s'active **que lorsqu'un lecteur multimédia est en lecture** (YouTube Music, Spotify, VLC…).

La détection de voix est faite en local par [Silero VAD](https://github.com/snakers4/silero-vad), c'est léger et rapide, et permet de distinguer la voix des autres bruits (testé avec les touches de clavier, bruit de chaise, toux du collègue... :D). 
Aucune voix n'est stockée ni envoyée vers l'extérieur.


## Installation

Prérequis : PipeWire (ou PulseAudio) avec `parec`, `pacat` et `pactl`, Python 3 avec GTK 3
et XApp (présents d'origine sur Linux Mint), numpy.

```bash
git clone https://github.com/jyhere/oui-dire.git
cd oui-dire
./install.sh
```

Le script prépare l'environnement Python et ajoute **Ouï-dire** (avec son icône micro) au menu
des applications. Il n'a pas besoin des droits administrateur : tout est installé pour
l'utilisateur courant.

| Commande | Effet |
|---|---|
| `./install.sh` | ajoute l'entrée au menu des applications |
| `./install.sh --autostart` | idem, et lance l'outil à chaque ouverture de session |
| `./install.sh --uninstall` | retire l'entrée du menu et le lancement automatique |

L'entrée de menu pointe vers le dossier cloné : si vous le déplacez, relancez `./install.sh`.

Pour lancer l'outil sans passer par le menu : `.venv/bin/python oui_dire.py`

## Utilisation

Une icône micro apparaît dans la barre des tâches.

- **Clic gauche** : pause / reprise (en pause, le micro est libéré).
- **Clic droit** : activation automatique, mode (signal seul ou signal + relais dans le casque),
  sensibilité, volume des voix relayées, paramètres, quitter.

La fenêtre **Paramètres…** permet de choisir le micro écouté, ainsi que la couleur, l'épaisseur
et le délai d'extinction de la bordure. La bordure y est affichée en aperçu et les changements
s'appliquent immédiatement.

Les réglages sont enregistrés dans `~/.config/oui-dire/config.json`.

Pour voir le score de voix en direct : `OUI_DIRE_DEBUG=1 .venv/bin/python oui_dire.py`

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
