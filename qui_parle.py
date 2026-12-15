#!/usr/bin/env python3
"""Qui parle ? — signale par une bordure lumineuse qu'une voix est détectée autour de soi.

Écoute le micro intégré du portable, et peut relayer la voix captée dans le casque.
"""
import json
import os
import subprocess
import sys
import threading
import time
from collections import deque

import cairo
import gi
import numpy as np
import onnxruntime

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("XApp", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk, XApp  # noqa: E402

from detector import FRAME_MS, Detector  # noqa: E402

APP_ID = "io.github.jyhere.QuiParle"
RATE = 16000
FRAME_BYTES = RATE * FRAME_MS // 1000 * 2  # s16le mono
CONFIG_PATH = os.path.join(GLib.get_user_config_dir(), "qui-parle", "config.json")

DEFAULTS = {
    "source": "",            # vide = micro intégré détecté automatiquement
    "mode": "signal",        # "signal" ou "relais"
    "auto": False,           # n'écouter que lorsqu'un lecteur multimédia est en lecture
    "sensitivity": "normale",
    "color": [1.0, 0.55, 0.0],
    "thickness": 14,
    "release_s": 1.5,
    "relay_volume": "moyen",
}

MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "silero_vad.onnx")

# sensibilité -> probabilité de voix (0 à 1) à partir de laquelle un bloc compte comme voisé
SENSITIVITY = {
    "faible": 0.7,
    "normale": 0.45,
    "élevée": 0.25,
}
# Le micro intégré capte très bas : on amplifie avant analyse pour que les voix
# lointaines soient dans la plage de niveaux que le modèle connaît.
TARGET_FLOOR = 0.01    # niveau auquel on ramène le bruit de fond (pleine échelle = 1)
MAX_VAD_GAIN = 30.0


class VoiceModel:
    """Silero VAD : donne, bloc par bloc, la probabilité que le son soit de la voix."""

    CONTEXT = 64

    def __init__(self):
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        self.session = onnxruntime.InferenceSession(
            MODEL_PATH, sess_options=options, providers=["CPUExecutionProvider"])
        self.sr = np.array(RATE, dtype=np.int64)
        self.reset()

    def reset(self):
        self.state = np.zeros((2, 1, 128), dtype=np.float32)
        self.context = np.zeros(self.CONTEXT, dtype=np.float32)
        self.floor = None  # estimation lente du bruit de fond

    def probability(self, samples):
        x = samples.astype(np.float32) / 32768.0
        # Gain calé sur le bruit de fond (et non sur les pics) : les frappes clavier,
        # fortes mais brèves, ne doivent pas rendre l'outil sourd aux voix lointaines.
        rms = max(float(np.sqrt(np.mean(x * x))), 1e-4)
        if self.floor is None or rms < self.floor:
            self.floor = rms
        else:
            self.floor *= 1.002
        gain = min(MAX_VAD_GAIN, max(1.0, TARGET_FLOOR / self.floor))
        x = np.tanh(x * gain)  # écrêtage doux des sons forts
        data = np.concatenate([self.context, x])[np.newaxis, :]
        out, self.state = self.session.run(
            None, {"input": data, "state": self.state, "sr": self.sr})
        self.context = x[-self.CONTEXT:]
        return float(out[0][0])

# volume du relais -> niveau maximal envoyé au casque (pleine échelle = 1).
# C'est un plafond : même un cri près du micro ne le dépasse pas.
RELAY_VOLUME = {
    "doux": 0.15,
    "moyen": 0.35,
    "fort": 0.65,
    "très fort": 1.0,
}
MAX_RELAY_GAIN = 150.0

PREROLL_FRAMES = 8  # ~240 ms rejoués au déclenchement, pour ne pas perdre le premier mot


def load_config():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    if cfg["sensitivity"] not in SENSITIVITY:
        cfg["sensitivity"] = DEFAULTS["sensitivity"]
    if cfg["relay_volume"] not in RELAY_VOLUME:
        cfg["relay_volume"] = DEFAULTS["relay_volume"]
    cfg.pop("relay_gain", None)
    return cfg


def save_config(cfg):
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


def pactl_json(*args):
    out = subprocess.run(
        ["pactl", "-f", "json", *args],
        capture_output=True, text=True, timeout=5, env={**os.environ, "LC_ALL": "C"},
    ).stdout
    return json.loads(out)


def find_builtin_mic():
    """Nom de la source PipeWire correspondant au micro intégré, ou None."""
    try:
        sources = [s for s in pactl_json("list", "sources") if not s["name"].endswith(".monitor")]
    except Exception:
        return None
    for s in sources:
        text = f"{s.get('description', '')} {s.get('active_port', '')}".lower()
        if "digital microphone" in text or "internal" in text or "mic1" in text:
            return s["name"]
    return None


def output_is_speaker():
    """Vrai si la sortie par défaut est le haut-parleur (relais interdit : effet Larsen)."""
    try:
        default = subprocess.run(["pactl", "get-default-sink"], capture_output=True,
                                 text=True, timeout=5).stdout.strip()
        for s in pactl_json("list", "sinks"):
            if s["name"] == default:
                return "speaker" in (s.get("active_port") or "").lower()
    except Exception:
        pass
    return False


class Listener(threading.Thread):
    """Capture le micro, détecte la voix et, en mode relais, la renvoie dans le casque."""

    def __init__(self, cfg, on_change, on_error):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.on_change = on_change      # appelé (depuis ce fil) avec True/False
        self.on_error = on_error
        self.stop_event = threading.Event()
        self.capture = None
        self.playback = None
        self.speaker_checked = 0.0
        self.speech_rms = None  # niveau moyen des voix captées (pleine échelle = 1)
        self.speaker = False

    def stop(self):
        self.stop_event.set()
        for proc in (self.capture, self.playback):
            if proc and proc.poll() is None:
                proc.terminate()

    def run(self):
        while not self.stop_event.is_set():
            source = self.cfg["source"] or find_builtin_mic()
            if not source:
                self.on_error("Micro intégré introuvable")
                self.stop_event.wait(5)
                continue
            try:
                self.listen(source)
            except Exception as exc:  # on ne laisse jamais mourir l'écoute en silence
                self.on_error(str(exc))
            self.on_change(False)
            self.close_playback()
            self.stop_event.wait(2)  # avant nouvelle tentative

    def listen(self, source):
        self.capture = subprocess.Popen(
            ["parec", f"--device={source}", "--format=s16le", f"--rate={RATE}", "--channels=1",
             "--latency-msec=30", "--client-name=Qui parle ?", "--stream-name=Écoute"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        detector = Detector(release_s=self.cfg["release_s"])
        preroll = deque(maxlen=PREROLL_FRAMES)
        model = VoiceModel()
        debug = os.environ.get("QUI_PARLE_DEBUG")
        while not self.stop_event.is_set():
            frame = self.capture.stdout.read(FRAME_BYTES)
            if len(frame) < FRAME_BYTES:
                raise RuntimeError("Capture du micro interrompue")
            samples = np.frombuffer(frame, dtype=np.int16)
            probability = model.probability(samples)
            voiced = probability >= SENSITIVITY[self.cfg["sensitivity"]]
            if voiced:  # suivi du niveau des voix, pour doser l'amplification du relais
                rms = max(float(np.sqrt(np.mean((samples / 32768.0) ** 2))), 1e-4)
                self.speech_rms = rms if self.speech_rms is None else 0.9 * self.speech_rms + 0.1 * rms
            if debug:
                print(f"voix {probability:4.2f} {'#' * round(probability * 40)}", flush=True)
            change = detector.feed(voiced)
            relay = self.cfg["mode"] == "relais"
            if change is not None:
                self.on_change(change)
                if change and relay:
                    for old in preroll:
                        self.play(old)
            if detector.active and relay:
                self.play(samples)
            elif not relay:
                self.close_playback()
            preroll.append(samples)

    def play(self, samples):
        now = time.monotonic()
        if now - self.speaker_checked > 5:
            self.speaker_checked = now
            self.speaker = output_is_speaker()
        if self.speaker:
            return
        if self.playback is None or self.playback.poll() is not None:
            self.playback = subprocess.Popen(
                ["pacat", "--playback", "--format=s16le", f"--rate={RATE}", "--channels=1",
                 "--latency-msec=40", "--client-name=Qui parle ?", "--stream-name=Relais voix"],
                stdin=subprocess.PIPE, stderr=subprocess.DEVNULL,
            )
        # Amplification automatique : une voix lointaine est ramenée au même niveau
        # d'écoute qu'une voix proche, puis plafonnée en douceur au volume choisi.
        ceiling = RELAY_VOLUME.get(self.cfg["relay_volume"], RELAY_VOLUME["moyen"])
        gain = min(MAX_RELAY_GAIN, max(1.0, 0.3 * ceiling / (self.speech_rms or 0.01)))
        boosted = ceiling * np.tanh(samples / 32768.0 * gain / ceiling) * 32767
        try:
            self.playback.stdin.write(boosted.astype(np.int16).tobytes())
            self.playback.stdin.flush()
        except (BrokenPipeError, OSError):
            self.playback = None

    def close_playback(self):
        if self.playback:
            try:
                self.playback.stdin.close()
            except OSError:
                pass
            self.playback.terminate()
            self.playback = None


def media_playing():
    """Vrai si un lecteur multimédia (YouTube Music dans le navigateur, Spotify, VLC…)
    est en cours de lecture, d'après ce que les lecteurs annoncent au bureau (MPRIS)."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        names = bus.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames",
            None, GLib.VariantType("(as)"), Gio.DBusCallFlags.NONE, 500, None).unpack()[0]
    except GLib.Error:
        return False
    for name in names:
        if not name.startswith("org.mpris.MediaPlayer2."):
            continue
        try:
            status = bus.call_sync(
                name, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties", "Get",
                GLib.Variant("(ss)", ("org.mpris.MediaPlayer2.Player", "PlaybackStatus")),
                GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, 500, None).unpack()[0]
        except GLib.Error:
            continue
        if status == "Playing":
            return True
    return False


AUTO_POLL_S = 2
AUTO_GRACE_POLLS = 4  # ~8 s sans lecture avant de se mettre en veille (changement de piste…)


class Border:
    """Liseré lumineux sur le pourtour de chaque écran, transparent aux clics."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.windows = []
        self.visible = False
        screen = Gdk.Screen.get_default()
        screen.connect("monitors-changed", lambda *_: self.rebuild())
        screen.connect("size-changed", lambda *_: self.rebuild())
        self.rebuild()

    def rebuild(self):
        for w in self.windows:
            w.destroy()
        self.windows = []
        display = Gdk.Display.get_default()
        t = int(self.cfg["thickness"])
        for i in range(display.get_n_monitors()):
            g = display.get_monitor(i).get_geometry()
            edges = {
                "top": (g.x, g.y, g.width, t),
                "bottom": (g.x, g.y + g.height - t, g.width, t),
                "left": (g.x, g.y, t, g.height),
                "right": (g.x + g.width - t, g.y, t, g.height),
            }
            for edge, (x, y, w, h) in edges.items():
                self.windows.append(self.make_strip(edge, x, y, w, h))
        if self.visible:
            self.show()

    def make_strip(self, edge, x, y, w, h):
        win = Gtk.Window(type=Gtk.WindowType.POPUP)
        win.set_app_paintable(True)
        win.set_accept_focus(False)
        visual = win.get_screen().get_rgba_visual()
        if visual:
            win.set_visual(visual)
        win.move(x, y)
        win.set_default_size(w, h)
        win.resize(w, h)
        win.connect("draw", self.draw, edge)
        win.realize()
        win.input_shape_combine_region(cairo.Region())  # laisse passer la souris
        return win

    def draw(self, widget, cr, edge):
        w, h = widget.get_allocated_width(), widget.get_allocated_height()
        r, g, b = self.cfg["color"]
        # dégradé : opaque au bord de l'écran, transparent vers l'intérieur
        coords = {"top": (0, 0, 0, h), "bottom": (0, h, 0, 0),
                  "left": (0, 0, w, 0), "right": (w, 0, 0, 0)}[edge]
        gradient = cairo.LinearGradient(*coords)
        gradient.add_color_stop_rgba(0.0, r, g, b, 0.95)
        gradient.add_color_stop_rgba(0.35, r, g, b, 0.75)
        gradient.add_color_stop_rgba(1.0, r, g, b, 0.0)
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source(gradient)
        cr.paint()
        return True

    def show(self):
        self.visible = True
        for w in self.windows:
            w.show_all()

    def hide(self):
        self.visible = False
        for w in self.windows:
            w.hide()


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.cfg = load_config()
        self.listener = None
        self.paused = False
        self.standby = False
        self.idle_polls = AUTO_GRACE_POLLS  # en mode auto, on démarre en veille
        self.speaking = False
        self.error = None
        self.border = None
        self.icon = None

    def do_activate(self):
        if self.icon:  # déjà lancé : une seule instance
            return
        self.hold()
        self.border = Border(self.cfg)
        self.icon = XApp.StatusIcon()
        self.icon.set_name("qui-parle")
        self.icon.connect("activate", self.on_icon_click)
        self.icon.set_secondary_menu(self.build_menu())
        self.update_listening()
        GLib.timeout_add_seconds(AUTO_POLL_S, self.poll_media)

    # --- écoute -----------------------------------------------------------
    def poll_media(self):
        if self.cfg["auto"] and not self.paused:
            if media_playing():
                self.idle_polls = 0
            else:
                self.idle_polls += 1
            self.update_listening()
        return True

    def update_listening(self):
        """Démarre ou arrête l'écoute selon la pause et, en mode auto, la lecture en cours."""
        self.standby = self.cfg["auto"] and self.idle_polls >= AUTO_GRACE_POLLS
        wanted = not self.paused and not self.standby
        if wanted and not self.listener:
            self.start_listening()
        elif not wanted and self.listener:
            self.stop_listening()
        self.refresh()

    def start_listening(self):
        self.error = None
        self.listener = Listener(
            self.cfg,
            on_change=lambda s, src=None: GLib.idle_add(self.on_voice, s),
            on_error=lambda msg: GLib.idle_add(self.on_error, msg),
        )
        self.listener.start()

    def stop_listening(self):
        if self.listener:
            self.listener.stop()
            self.listener = None
        self.speaking = False

    def on_voice(self, speaking):
        if self.paused or not self.listener:
            return False
        self.speaking = speaking
        if speaking:
            self.error = None
        self.refresh()
        return False

    def on_error(self, message):
        self.error = message
        self.refresh()
        return False

    # --- interface --------------------------------------------------------
    def refresh(self):
        if self.speaking and not self.paused:
            self.border.show()
        else:
            self.border.hide()
        if self.paused:
            icon, tip = "microphone-sensitivity-muted-symbolic", "En pause (micro libéré)"
        elif self.standby:
            icon, tip = "microphone-sensitivity-low-symbolic", "En veille, micro libéré (aucune lecture en cours)"
        elif self.error:
            icon, tip = "dialog-warning-symbolic", self.error
        elif self.speaking:
            icon, tip = "microphone-sensitivity-high-symbolic", "Quelqu'un parle"
        else:
            mode = "signal + relais casque" if self.cfg["mode"] == "relais" else "signal visuel"
            icon, tip = "audio-input-microphone-symbolic", f"À l'écoute ({mode})"
        self.icon.set_icon_name(icon)
        self.icon.set_tooltip_text(f"Qui parle ? — {tip}")

    def on_icon_click(self, _icon, button, _time):
        if button == 1:
            self.pause_item.set_active(not self.paused)

    def build_menu(self):
        menu = Gtk.Menu()

        self.pause_item = Gtk.CheckMenuItem(label="Pause")
        self.pause_item.connect("toggled", self.on_pause_toggled)
        menu.append(self.pause_item)

        auto_item = Gtk.CheckMenuItem(label="Activation automatique (quand de la musique joue)")
        auto_item.set_active(self.cfg["auto"])
        auto_item.connect("toggled", self.on_auto_toggled)
        menu.append(auto_item)
        menu.append(Gtk.SeparatorMenuItem())

        self.add_radio_group(menu, "mode", [
            ("signal", "Signal visuel seul"),
            ("relais", "Signal + voix relayée dans le casque"),
        ])
        menu.append(Gtk.SeparatorMenuItem())

        sub = Gtk.Menu()
        self.add_radio_group(sub, "sensitivity", [
            ("faible", "Faible (voix proches)"),
            ("normale", "Normale"),
            ("élevée", "Élevée (voix lointaines)"),
        ])
        sensitivity = Gtk.MenuItem(label="Sensibilité")
        sensitivity.set_submenu(sub)
        menu.append(sensitivity)

        sub = Gtk.Menu()
        self.add_radio_group(sub, "relay_volume", [(v, v.capitalize()) for v in RELAY_VOLUME])
        volume = Gtk.MenuItem(label="Volume des voix relayées")
        volume.set_submenu(sub)
        menu.append(volume)
        menu.append(Gtk.SeparatorMenuItem())

        quit_item = Gtk.MenuItem(label="Quitter")
        quit_item.connect("activate", lambda *_: self.on_quit())
        menu.append(quit_item)
        menu.show_all()
        return menu

    def add_radio_group(self, menu, key, choices):
        group = None
        for value, label in choices:
            item = Gtk.RadioMenuItem(label=label, group=group)
            group = group or item
            item.set_active(self.cfg[key] == value)
            item.connect("toggled", self.on_choice, key, value)
            menu.append(item)

    def on_choice(self, item, key, value):
        if item.get_active() and self.cfg[key] != value:
            self.cfg[key] = value  # lu à chaud par le fil d'écoute
            save_config(self.cfg)
            self.refresh()

    def on_pause_toggled(self, item):
        self.paused = item.get_active()
        self.update_listening()

    def on_auto_toggled(self, item):
        self.cfg["auto"] = item.get_active()
        save_config(self.cfg)
        self.idle_polls = 0 if media_playing() else AUTO_GRACE_POLLS
        self.update_listening()

    def on_quit(self):
        self.stop_listening()
        self.quit()


if __name__ == "__main__":
    sys.exit(App().run(sys.argv))
