#!/bin/sh
# Envoie la configuration du depot sur le Pi et recharge les services.
# Usage : ./deploy.sh [--voix] [--force] [hote]   (defaut : klipsch)
#   Les annonces manquantes sont toujours generees ; --voix les regenere toutes (~1 min 30).
#   Si stations.tsv ou config.json ont ete modifies sur le Pi (interface web),
#   le deploiement s'arrete : lancer ./pull.sh d'abord, ou --force pour les ecraser.
set -e
VOIX="" FORCE=0
while [ $# -gt 0 ]; do
    case "$1" in
        --voix) VOIX="--tout" ;;
        --force) FORCE=1 ;;
        *) break ;;
    esac
    shift
done
HOTE="${1:-klipsch}"
cd "$(dirname "$0")"

if [ "$FORCE" = 0 ]; then
    for f in .local/share/radio-bouton/stations.tsv .local/share/radio-bouton/config.json; do
        # modifie sur le Pi = differe de la version du depot ET du dernier commit
        # (un fichier modifie seulement dans le depot ne bloque pas)
        ssh "$HOTE" "test -f ~/$f" || continue
        ssh "$HOTE" "cat ~/$f" > "${TMPDIR:-/tmp}/deploy-pi.$$"
        if ! cmp -s "${TMPDIR:-/tmp}/deploy-pi.$$" "home/$f" &&
           ! git show "HEAD:home/$f" 2>/dev/null | cmp -s - "${TMPDIR:-/tmp}/deploy-pi.$$"; then
            rm -f "${TMPDIR:-/tmp}/deploy-pi.$$"
            echo "!! ~/$f a ete modifie sur le Pi (interface web ?)."
            echo "   ./pull.sh pour recuperer ces modifications, ou ./deploy.sh --force pour les ecraser."
            exit 1
        fi
        rm -f "${TMPDIR:-/tmp}/deploy-pi.$$"
    done
fi

# Pas de "." dans l'archive : sinon tar change les permissions du repertoire personnel du Pi.
# COPYFILE_DISABLE / --no-xattrs : pas de metadonnees macOS dans l'archive.
export COPYFILE_DISABLE=1
echo "==> fichiers utilisateur -> $HOTE:~"
tar --no-xattrs -C home -cf - .config .local | ssh "$HOTE" 'tar -C ~ -xf - && chmod +x ~/.local/bin/radio-bouton ~/.local/bin/radio-voix ~/.local/bin/radio-admin ~/.local/bin/soloist-update'

echo "==> fichiers systeme (udev, sysctl, swap, cloud-init, avahi)"
tar --no-xattrs -C etc -cf - udev sysctl.d rpi cloud avahi systemd | ssh "$HOTE" 'T=$(mktemp -d) && tar -C "$T" -xf - &&
  sudo install -m 644 "$T"/udev/rules.d/* /etc/udev/rules.d/ &&
  sudo install -m 644 "$T"/sysctl.d/* /etc/sysctl.d/ &&
  sudo install -D -m 644 -t /etc/rpi/swap.conf.d "$T"/rpi/swap.conf.d/* &&
  sudo install -D -m 644 -t /etc/cloud "$T"/cloud/cloud-init.disabled &&
  if ! cmp -s "$T"/avahi/avahi-daemon.conf /etc/avahi/avahi-daemon.conf; then
    sudo install -m 644 "$T"/avahi/avahi-daemon.conf /etc/avahi/ && sudo systemctl restart avahi-daemon; fi &&
  sudo install -m 644 "$T"/systemd/system/* /etc/systemd/system/ && sudo systemctl daemon-reload &&
  sudo systemctl enable -q --now avahi-nom.timer &&
  rm -rf "$T" && sudo udevadm control --reload && sudo /usr/sbin/sysctl -q --system'

ssh "$HOTE" '
  cut -f2 ~/.local/share/radio-bouton/stations.tsv > ~/.config/mpd/playlists/radios.m3u
  systemctl --user daemon-reload
  systemctl --user enable -q radio-admin
'
echo "==> annonces vocales"
ssh "$HOTE" "~/.local/bin/radio-voix $VOIX 2>&1 | grep -v -E '^(INFO|WARNING)'"

echo "==> redemarrage de mpd, radio-bouton et radio-admin (soloist n'est pas redemarre)"
ssh "$HOTE" 'systemctl --user restart mpd radio-bouton radio-admin && sleep 3 && systemctl --user is-active mpd radio-bouton radio-admin soloist'
echo "Interface web : http://$(ssh "$HOTE" hostname).local"
echo "Si soloist.service a change : ssh $HOTE systemctl --user restart soloist"
