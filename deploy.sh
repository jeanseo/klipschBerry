#!/bin/sh
# Envoie la configuration du depot sur le Pi et recharge les services.
# Usage : ./deploy.sh [hote]        (defaut : klipsch)
#         ./deploy.sh --voix [hote] (regenere aussi les annonces vocales, ~1 min 30)
set -e
VOIX=0
[ "$1" = "--voix" ] && { VOIX=1; shift; }
HOTE="${1:-klipsch}"
cd "$(dirname "$0")"

# Pas de "." dans l'archive : sinon tar change les permissions du repertoire personnel du Pi.
# COPYFILE_DISABLE / --no-xattrs : pas de metadonnees macOS dans l'archive.
export COPYFILE_DISABLE=1
echo "==> fichiers utilisateur -> $HOTE:~"
tar --no-xattrs -C home -cf - .config .local | ssh "$HOTE" 'tar -C ~ -xf - && chmod +x ~/.local/bin/radio-bouton ~/.local/bin/radio-voix ~/.local/bin/soloist-update'

echo "==> regle udev"
tar --no-xattrs -C etc -cf - udev | ssh "$HOTE" 'T=$(mktemp -d) && tar -C "$T" -xf - && sudo install -m 644 "$T"/udev/rules.d/* /etc/udev/rules.d/ && rm -rf "$T" && sudo udevadm control --reload'

ssh "$HOTE" '
  cut -f2 ~/.local/share/radio-bouton/stations.tsv > ~/.config/mpd/playlists/radios.m3u
  systemctl --user daemon-reload
'
if [ "$VOIX" = 1 ]; then
    echo "==> annonces vocales"
    ssh "$HOTE" '~/.local/bin/radio-voix 2>&1 | grep -v -E "^(INFO|WARNING)"'
fi

echo "==> redemarrage de mpd et radio-bouton (soloist n'est pas redemarre)"
ssh "$HOTE" 'systemctl --user restart mpd radio-bouton && sleep 3 && systemctl --user is-active mpd radio-bouton soloist'
echo "Si soloist.service a change : ssh $HOTE systemctl --user restart soloist"
