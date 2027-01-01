# klipschBerry

Raspberry Pi 3 B+ branché en USB sur une enceinte Klipsch, qui sert à la fois de :

- **récepteur Spotify Connect** (appareil « Klipsch »), avec [Spotify Soloist](https://soloist-builds.spotifycdn.com/) ;
- **radio** France Inter, FIP et ses webradios, et Radio Nova, avec MPD ;
- **commande par un encodeur rotatif KY-040** nu (bouton qui tourne et se clique), avec des annonces vocales générées par [Piper](https://github.com/OHF-Voice/piper1-gpl).

## Le bouton

Un encodeur rotatif KY-040 : on le tourne par crans, et on clique en appuyant sur l'axe.

| Geste | Pi allumé | Pi éteint |
|---|---|---|
| rotation sens horaire | la radio se coupe, puis la station suivante est annoncée par la voix (la radio démarre 1,5 s après le dernier cran ; plusieurs crans rapides sautent plusieurs stations avec une seule annonce) ; si la radio était arrêtée (Spotify, pause), le premier cran reprend la station écoutée en dernier | |
| rotation sens inverse | station précédente, de la même façon | |
| clic | pause / lecture : la radio en cours s'arrête, Spotify en cours sur l'enceinte se met en pause ; si rien ne joue, reprise de la dernière source (Spotify s'il était en pause sur l'enceinte et écouté en dernier, sinon la dernière station) | démarre le Pi, puis « Radio prête » ; si la radio était la dernière source écoutée, la dernière station est annoncée et reprend aussitôt (pas si l'enceinte est éteinte) |
| double clic rapide | ajoute le titre en cours à la playlist Spotify choisie dans l'interface web (voir plus bas) ; une annonce confirme : ajouté, déjà présent ou titre non trouvé | |
| triple clic rapide | coupe la radio ou Spotify et lance, au choix dans l'interface web : un morceau Spotify précis à partir de la seconde de départ réglée, ou une playlist à partir d'un titre tiré au hasard, puis en lecture aléatoire | |
| maintien 5 s | « Extinction », puis arrêt propre du Pi | |

Entre Spotify et la radio, c'est toujours la dernière action qui gagne :

- tourner le bouton met Spotify en pause, seulement si Klipsch est l'appareil Spotify actif ;
- quand Spotify se met à jouer sur l'enceinte, la radio s'arrête.

### Câblage

Encodeur KY-040 nu (sans carte) : 3 broches d'un côté pour la rotation (`A`, `C` commun au milieu, `B`), 2 de l'autre pour le clic (`S1`, `S2`, sans sens).

```
              A   C   B
              │   │   │
           ┌──┴───┴───┴──┐
           │     (◎)     │   axe vers soi
           └───┬─────┬───┘
               │     │
              S1    S2
```

| Encodeur | Pi |
|---|---|
| `A` | **GPIO17 (pin 11)** |
| `C` | **masse (pin 9)** |
| `B` | **GPIO27 (pin 13)** |
| `S1` | **GPIO3 (pin 5)** |
| `S2` | **masse (pin 14)** |

Aucune résistance ni alimentation à ajouter : `radio-bouton` active les résistances de tirage internes du Pi sur GPIO17 et GPIO27, et le GPIO3 a la sienne sur la carte du Pi.

Le clic doit rester sur le GPIO3 : c'est la seule broche qui peut rallumer un Pi 3 arrêté. L'I2C doit donc rester désactivé.

Si le sens de rotation est inversé, échanger les fils `A` et `B` (ou les variables d'environnement `RADIO_CLK` et `RADIO_DT` du service). En cas de crans sautés ou doublés, un condensateur de 100 nF entre `A` et `C` et un autre entre `B` et `C` filtrent les rebonds.

```
 pin 1  3V3    ● ●  pin 2
 pin 3  GPIO2  ● ●  pin 4
 pin 5  GPIO3  ● ●  pin 6           S1 ──► pin 5
 pin 7  GPIO4  ● ●  pin 8
 pin 9  GND    ● ●  pin 10          C  ──► pin 9
 pin 11 GPIO17 ● ●  pin 12          A  ──► pin 11
 pin 13 GPIO27 ● ●  pin 14          B  ──► pin 13,  S2 ──► pin 14
```

## Interface web

**http://jean-klipsch.local** (ou http://192.168.1.37), depuis le réseau local :

- ajouter, supprimer, renommer et réordonner les stations, leur donner un logo (adresse d'une image, 6e colonne de `stations.tsv`), les activer ou les désactiver (une station désactivée est sautée par le bouton), régler leur volume, modifier l'url des flux, la prononciation (texte lu à la place du nom), tester un flux dans le navigateur ;
- modifier les annonces système (« Radio arrêtée », « Radio prête », « Extinction ») ;
- générer les annonces vocales manquantes et les écouter ;
- connecter l'API Spotify et choisir la playlist du double appui, saisir la clé OpenAPI Radio France ;
- délai de l'**arrêt automatique** quand l'enceinte est éteinte ;
- onglet **Lecture** (page d'accueil) : titre, artiste et source en cours, actualisés toutes les 5 s ; pour Spotify (si l'enceinte est l'appareil actif), pochette, album, playlist et avancement ; pour la radio, nom de la station, titre diffusé et pochette si Radio France la fournit, sinon le logo de la station (livemeta de Radio France, puis OpenAPI, puis API Nova, puis titre ICY, gardé 20 s en cache pour ménager le quota OpenAPI) ; bouton **J'aime** : pour Spotify, ajoute le morceau aux « Titres likés » (ou l'en retire, le cœur plein indique un titre déjà liké) ; pour la radio, ajoute le titre diffusé à la playlist du double appui (même recherche sur Spotify, en vérifiant l'artiste ; le bouton indique « Ajouté à » ou « Déjà dans ») ; en dessous, choix de la source : Spotify (reprise de la lecture sur l'enceinte) ou une des stations actives, et bouton « Arrêter ». La commande passe par `radio-bouton` (socket `~/.local/share/radio-bouton/commande.sock`) : tourner le bouton continue ensuite à partir de la station choisie ;
- onglet **Journal** : messages des services (`radio-bouton`, `radio-admin`, `soloist`, `mpd`, `soloist-update`) depuis le démarrage du Pi, avec leur état, un filtre et l'actualisation automatique ;
- choisir ce que lance le triple appui : un morceau précis (lien `open.spotify.com`, URI `spotify:…` ou identifiant ; morceau, album ou playlist) et la seconde de départ, ou une playlist de la bibliothèque Spotify (créée ou suivie, ou les « Titres likés »), lue à partir d'un titre tiré au hasard.

**Application sur le téléphone** : l'interface s'installe comme une application (PWA : nom « Klipsch », icône de radio, plein écran, ouverture sur l'onglet Lecture).

- iPhone (Safari) : Partager, puis « Sur l'écran d'accueil ».
- Android (Chrome) : menu ⋮, puis « Ajouter à l'écran d'accueil ». En http, Chrome crée un simple raccourci qui s'ouvre dans un onglet : l'installation complète (fenêtre à part) et le service worker exigent https.

Le service worker (page gardée en cache quand le Pi est éteint) ne fonctionne donc qu'en https ou sur `localhost` ; en http sur le réseau local, le navigateur l'ignore, sans gêner le reste. Les icônes sont dans `home/.local/share/radio-admin/` (`icone.svg`, d'où sont tirés les PNG).

`radio-bouton` relit `stations.tsv` et `config.json` à chaque geste : rien à redémarrer. Toutes les annonces sont nommées d'après le texte lu (`st-<sha1>.wav`), donc réordonner ne demande pas de régénérer. L'interface n'a pas de mot de passe : ne pas l'exposer hors du réseau local.

Après des modifications faites dans l'interface, `./pull.sh` les rapatrie dans le dépôt. `./deploy.sh` refuse d'écraser des modifications non rapatriées (sauf `--force`).

### Double clic : ajouter le titre en cours à une playlist

Les clics sont comptés : l'action part 0,6 s après le dernier clic. Un clic simple (pause / lecture) réagit donc avec 0,6 s de retard.

Le titre en cours vient :

- de Spotify, si l'enceinte est l'appareil Spotify actif et joue ;
- sinon de la radio, pour France Inter et les Fip : [OpenAPI Radio France](https://developers.radiofrance.fr) (GraphQL, clé personnelle à saisir dans l'interface web, 1000 requêtes par jour), puis en secours l'API publique « livemeta » (qui n'a ni Fip Pop ni Fip Hip-Hop) ;
- pour Radio Nova (et ses webradios), de l'API du site nova.fr (`https://www.nova.fr/api/tracks`, non documentée), le flux ne transmettant pas de titre ;
- pour les autres radios, du titre ICY du flux.

Le titre est ensuite cherché sur Spotify, en vérifiant l'artiste.

L'ajout passe par l'API web Spotify, qui demande une app développeur (gratuite, compte Premium requis) :

1. sur [developer.spotify.com/dashboard](https://developer.spotify.com/dashboard), créer une app, API « Web API », adresse de redirection `http://127.0.0.1:8888/callback` ;
2. dans l'interface web, coller le Client ID, cliquer sur « Se connecter à Spotify », autoriser, puis coller l'adresse de la page d'erreur (127.0.0.1) qui s'affiche ensuite ;
3. choisir la playlist (seules les playlists dont on est propriétaire ou collaboratives sont proposées).

Le mode playlist du triple appui lance la lecture par cette même API, sur l'appareil « Klipsch » (droits `user-modify-playback-state` et `user-read-playback-state`, plus `user-library-read` pour les titres likés : une connexion faite avant le 8 décembre 2026 doit être refaite ; sinon la playlist est lue depuis son premier titre).

Le bouton « J'aime » de l'onglet Lecture demande en plus le droit `user-library-modify` : une connexion faite avant le 13 décembre 2026 doit être refaite (Déconnecter, puis se reconnecter), l'interface le rappelle dans la section Double appui.

Les jetons sont dans `~/.local/share/radio-bouton/spotify-auth.json` sur le Pi (hors dépôt), la clé OpenAPI Radio France dans `~/.local/share/radio-bouton/radiofrance-cle`.

## Économie d'énergie

- **Radio coupée avec l'enceinte** : quand l'enceinte disparaît (éteinte) depuis 10 s, `radio-bouton` arrête la radio, pour ne plus télécharger le flux pour rien. Si l'enceinte revient avant l'arrêt automatique et que rien n'a été lancé entre-temps, la radio reprend sur la même station. Le délai de 10 s évite de couper la radio quand le sélecteur de source de l'enceinte interrompt l'USB (environ 2 s).
- **Arrêt automatique** : `radio-bouton` éteint le Pi quand l'enceinte USB est absente (enceinte éteinte) depuis `arret_auto_min` minutes (`config.json`, 60 par défaut, 0 = jamais, réglable dans l'interface web). Un clic sur le bouton le rallume. Pendant l'arrêt, la Klipsch n'apparaît plus dans Spotify et l'interface web est inaccessible.
- **Bluetooth et sortie jack désactivés** dans `/boot/firmware/config.txt` (fichier système, non géré par `deploy.sh`) ; le service `bluetooth` est désactivé :

  ```
  dtparam=audio=off
  dtoverlay=disable-bt
  ```

  La version d'origine est sauvegardée sur le Pi dans `/boot/firmware/config.txt.avant-economie`.

## Fiabilité

- **Reprise des flux** : si la radio s'arrête sans qu'on l'ait demandé (coupure Wi-Fi, flux en panne), `radio-bouton` la relance, avec une attente croissante entre les essais (10 s, 20 s, 40 s… jusqu'à 5 min). Les coupures et reprises apparaissent dans le journal.
- **Sortie audio perdue** : après une coupure USB (sélecteur de source, veille de l'enceinte), WirePlumber ne recrée parfois pas la sortie de l'enceinte. Il ne reste alors que « Dummy Output » et la radio comme Spotify jouent sans son. Si l'enceinte est branchée sans sortie PipeWire depuis 20 s, `radio-bouton` relance WirePlumber (au plus une fois toutes les 5 min) et le note dans le journal. À la main : `ssh klipsch 'systemctl --user restart wireplumber'`.
- **Expiration de Soloist** : les builds expirent 90 jours après leur compilation. L'onglet Journal de l'interface affiche la version, la date d'expiration, le résultat de la dernière mise à jour (noté par `soloist-update` dans `~/.local/share/radio-bouton/soloist-update.json`) et permet de lancer une mise à jour. Un bandeau d'alerte apparaît quand il reste moins de 14 jours ou que la dernière mise à jour a échoué.
- **Nom sur le réseau** (`jean-klipsch.local`) : Avahi ne publie qu'en IPv4 (`etc/avahi/avahi-daemon.conf`). En IPv6, le changement d'adresse juste après la connexion Wi-Fi lui faisait croire que son nom était déjà pris : il se renommait `Jean-Klipsch-2.local` et l'interface web n'était plus joignable par son nom. En plus, `avahi-nom.timer` vérifie le nom toutes les 5 minutes et redémarre Avahi s'il a changé.
- **Carte SD** : on limite les écritures plutôt que de passer le système en lecture seule, car `config.json`, les annonces et les jetons Spotify (renouvelés à chaque connexion) doivent être conservés.
  - journal système en mémoire (réglage par défaut de Raspberry Pi OS), racine montée en `noatime` ;
  - swap uniquement compressé en RAM, sans fichier sur la carte (`etc/rpi/swap.conf.d/90-klipsch.conf`) ;
  - cache audio de Soloist dans `/tmp` (en RAM, 100 Mo) ;
  - cloud-init désactivé (`etc/cloud/cloud-init.disabled`) : il ne sert qu'au premier démarrage et écrivait ses journaux à chaque démarrage (le démarrage passe aussi de 43 s à 26 s).

## Contenu du dépôt

Les fichiers sont rangés au même endroit que sur le Pi : `home/` correspond à `~`, et `etc/` à `/etc`.

| Fichier | Rôle |
|---|---|
| `home/.local/bin/radio-bouton` | lit le bouton, pilote MPD, se coordonne avec Spotify (service `radio-bouton.service`) |
| `home/.local/bin/radio-voix` | génère les annonces `.wav` manquantes avec Piper à partir de `stations.tsv` (`--tout` : toutes) |
| `home/.local/bin/radio_commun.py` | code partagé : annonces par défaut, titre en cours des radios (API Radio France), API web Spotify |
| `home/.local/bin/radio-admin` | interface web d'administration, port 80 (service `radio-admin.service`) |
| `home/.local/share/radio-admin/` | icônes de l'application web (PWA) |
| `etc/sysctl.d/50-radio-admin.conf` | autorise les services utilisateur à écouter sur le port 80 |
| `etc/rpi/swap.conf.d/90-klipsch.conf` | swap en RAM seulement (zram), sans fichier sur la carte SD |
| `etc/cloud/cloud-init.disabled` | désactive cloud-init après l'installation |
| `etc/avahi/avahi-daemon.conf` | Avahi (nom `.local`) en IPv4 seulement |
| `etc/systemd/system/avahi-nom.*` | toutes les 5 minutes, redémarre Avahi s'il a perdu le nom du Pi |
| `home/.local/bin/soloist-update` | met à jour Soloist (ses builds expirent au bout de 90 jours), lancé chaque semaine par `soloist-update.timer` |
| `home/.local/share/radio-bouton/stations.tsv` | les stations, dans l'ordre du cycle : `nom<TAB>url[<TAB>prononciation[<TAB>volume[<TAB>actif]]]` ; la prononciation est le texte lu par la voix à la place du nom (ex. « Fip Grouve »), le volume est en % du maximum (60 par défaut, à peu près l'ancien niveau), `actif` vaut `0` pour une station désactivée (vide = active) |
| `home/.config/mpd/mpd.conf` | MPD en service utilisateur, sortie PipeWire, port 6600, volume logiciel (volume par station) |
| `home/.config/wireplumber/wireplumber.conf.d/90-klipsch-mpd.conf` | le flux de MPD sort toujours à 100 % dans PipeWire, sans reprendre le volume mémorisé pour les flux « musique » (partagé avec Spotify) ; après modification, redémarrer `wireplumber` puis `mpd` (MPD garde en mémoire le dernier volume imposé) |
| `home/.local/share/radio-bouton/config.json` | triple appui (`triple` : `mode` = `titre` ou `playlist` ; `uri`, `debut_s` ; `playlist_id`, `playlist_nom`), textes des annonces système (`annonces`), playlist du double appui (`double`), délai de l'arrêt automatique (`arret_auto_min`) |
| `home/.config/systemd/user/*.service` | services utilisateur : `radio-bouton`, `radio-admin`, `soloist`, `soloist-update` |
| `etc/udev/rules.d/90-klipsch.rules` | crée l'unité `dev-klipsch.device` quand l'enceinte USB apparaît, et lance `soloist` |
| `deploy.sh` | envoie le dépôt sur le Pi et redémarre `mpd` et `radio-bouton` |
| `pull.sh` | recopie dans le dépôt les fichiers modifiés directement sur le Pi |

Certains éléments sont volontairement **absents** du dépôt :

- les identifiants Spotify (`~/.local/share/soloist/` et `~/.local/share/radio-bouton/spotify-auth.json`) ;
- la clé OpenAPI Radio France (`~/.local/share/radio-bouton/radiofrance-cle`) ;
- le binaire `soloist` ;
- le modèle de voix Piper et son environnement Python ;
- les annonces `.wav`.

Tous sont recréés lors de l'installation.

## Utilisation au quotidien

```sh
./deploy.sh            # après une modification dans le dépôt (génère aussi les annonces manquantes)
./deploy.sh --voix     # idem, en régénérant toutes les annonces
./pull.sh && git diff  # après une modification faite sur le Pi ou dans l'interface web
```

Pour ajouter une station, le plus simple est l'interface web ; sinon ajoute une ligne `Nom<TAB>url` dans `stations.tsv` puis lance `./deploy.sh`. Pour changer de voix, lance sur le Pi `radio-voix --tout fr_FR-tom-medium`.

Les journaux des services ne sont pas conservés sur le disque. Pour les consulter :

```sh
ssh klipsch systemctl --user status radio-bouton
```

## Installation sur un Pi neuf

Ces étapes ont été écrites pour Raspberry Pi OS basé sur Debian 13 (trixie), avec PipeWire. L'utilisateur doit être dans le groupe `gpio` et avoir accès à `sudo` sans mot de passe, ce qui est le cas par défaut sur Raspberry Pi OS. `sudo` sert à éteindre le Pi depuis le bouton.

1. **Paquets.** MPD tourne en service utilisateur, donc on désactive l'instance système :
   ```sh
   sudo apt install mpd mpc python3-gpiozero python3-venv
   sudo systemctl disable --now mpd.service mpd.socket
   mkdir -p ~/.config/mpd/playlists ~/.local/share/mpd/music ~/.local/share/radio-bouton/voix ~/.local/share/piper-voix
   ```
2. **Lancement des services sans session ouverte** :
   ```sh
   sudo loginctl enable-linger $USER
   ```
3. **Fichiers du dépôt.** Depuis le Mac, lance `./deploy.sh <hote>`.
4. **Piper**, avec la voix française « siwis » :
   ```sh
   python3 -m venv ~/.local/share/piper-venv
   ~/.local/share/piper-venv/bin/pip install piper-tts
   ~/.local/bin/radio-voix          # télécharge la voix et génère les annonces
   ```
5. **Soloist** : installe-le avec `~/.local/bin/soloist-update`, puis connecte l'appareil « Klipsch » une première fois depuis l'application Spotify (Premium requis). Si `soloist` demande une clé d'API, utilise `soloist setup-api-key`.
6. **Activation des services** :
   ```sh
   systemctl --user daemon-reload
   systemctl --user enable --now mpd.service radio-bouton.service radio-admin.service soloist.service soloist-update.timer
   ```

Le nom de la sortie audio (`alsa_output.usb-Actions_USB_HID___Audio_Source_ACTIONS-DEV-SN0-01.analog-stereo`) et les identifiants USB `10d6:dd00` de la règle udev sont propres à cette enceinte. Avec une autre enceinte, adapte-les dans `soloist.service`, `90-klipsch.rules` et `radio-bouton` (fonction `annoncer_pret`).

## Bon à savoir

- Le bouton de sélection de source de l'enceinte coupe la liaison USB pendant environ 2 s. Les touches de l'enceinte ne remontent aucune commande au Pi.
- Chaque annonce commence par 0,5 s de silence, sinon le début est coupé pendant que l'enceinte USB sort de veille.
- `soloist` tourne avec `--ws 127.0.0.1:0` : son interface de commande (`soloist ctl …`) n'écoute que sur le Pi lui-même.
