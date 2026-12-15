#!/usr/bin/env bash
# Installe « Qui parle ? » pour l'utilisateur courant : environnement Python,
# entrée dans le menu des applications et, sur demande, lancement à l'ouverture de session.
#
#   ./install.sh               menu des applications seulement
#   ./install.sh --autostart   menu + lancement automatique à l'ouverture de session
#   ./install.sh --uninstall   retire l'entrée du menu et le lancement automatique
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MENU="${XDG_DATA_HOME:-$HOME/.local/share}/applications/qui-parle.desktop"
AUTOSTART="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/qui-parle.desktop"

if [[ "${1:-}" == "--uninstall" ]]; then
    rm -f "$MENU" "$AUTOSTART"
    echo "Entrée de menu et lancement automatique retirés."
    exit 0
fi

if [[ ! -x "$DIR/.venv/bin/python" ]]; then
    python3 -m venv --system-site-packages "$DIR/.venv"
fi
"$DIR/.venv/bin/pip" install --quiet -r "$DIR/requirements.txt"

desktop_entry() {
    cat <<ENTRY
[Desktop Entry]
Type=Application
Name=Qui parle ?
Comment=Signale par une bordure lumineuse qu'une voix est détectée
Exec="$DIR/.venv/bin/python" "$DIR/qui_parle.py"
Icon=audio-input-microphone
Categories=Utility;
Terminal=false
ENTRY
}

mkdir -p "$(dirname "$MENU")"
desktop_entry > "$MENU"
echo "Ajouté au menu des applications : $MENU"

if [[ "${1:-}" == "--autostart" ]]; then
    mkdir -p "$(dirname "$AUTOSTART")"
    { desktop_entry; echo "X-GNOME-Autostart-enabled=true"; echo "X-GNOME-Autostart-Delay=10"; } > "$AUTOSTART"
    echo "Lancement à l'ouverture de session activé : $AUTOSTART"
fi
