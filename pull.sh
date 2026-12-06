#!/bin/sh
# Recopie dans le depot les fichiers suivis, tels qu'ils sont sur le Pi
# (apres une modification faite directement sur le Pi). Verifier ensuite avec git diff.
# Usage : ./pull.sh [hote]   (defaut : klipsch)
set -e
HOTE="${1:-klipsch}"
cd "$(dirname "$0")"

for f in $(cd home && find . -type f | sed 's#^\./##'); do
    scp -q "$HOTE:$f" "home/$f" && echo "home/$f"
done
for f in $(cd etc && find . -type f | sed 's#^\./##'); do
    scp -q "$HOTE:/etc/$f" "etc/$f" && echo "etc/$f"
done
git status --short
