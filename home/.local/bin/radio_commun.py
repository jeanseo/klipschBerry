"""Code partage par radio-bouton, radio-admin et radio-voix.

- textes par defaut des annonces systeme et nom des fichiers de voix
- titre en cours sur une radio (OpenAPI puis livemeta de Radio France, sinon titre ICY via MPD)
- API web Spotify (OAuth PKCE) : recherche d'un titre, ajout a une playlist, titres likes,
  lecture d'une playlist a partir d'un titre tire au hasard
"""
import base64
import fcntl
import hashlib
import json
import os
import random
import re
import secrets
import subprocess
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = Path.home() / ".local/share/radio-bouton"
CONFIG = BASE / "config.json"
AUTH = BASE / "spotify-auth.json"   # jetons Spotify : secret, hors depot
VERROU_AUTH = BASE / "spotify-auth.lock"   # un seul processus rafraichit le jeton a la fois
CLE_RF = BASE / "radiofrance-cle"   # cle OpenAPI Radio France : secret, hors depot

ANNONCES_DEFAUT = {
    "arret": "Radio arrêtée",
    "pret": "Radio prête",
    "extinction": "Extinction",
    "ajout_ok": "Ajouté à la playlist",
    "ajout_deja": "Déjà dans la playlist",
    "ajout_echec": "Titre non trouvé",
}
ANNONCES_LIBELLES = {
    "arret": "Arrêt (bouton Arrêter de l'interface)",
    "pret": "Démarrage du Pi",
    "extinction": "Extinction (maintien 5 s)",
    "ajout_ok": "Double clic : titre ajouté",
    "ajout_deja": "Double clic : déjà présent",
    "ajout_echec": "Double clic : titre non trouvé",
}


def voix_texte(texte):
    """Fichier d'annonce : sha1 du texte lu, 12 caracteres (meme calcul dans radio-voix)."""
    return f"st-{hashlib.sha1(texte.strip().encode()).hexdigest()[:12]}.wav"


def lire_config():
    try:
        return json.loads(CONFIG.read_text())
    except Exception:
        return {}


VOLUME_ANNONCES_DEFAUT = 100   # % ; volume_annonces dans config.json

def volume_annonces(cfg=None):
    """Volume des annonces vocales en % (5 a 100), independant du volume des radios."""
    try:
        return max(5, min(100, int((cfg if cfg is not None else lire_config()).get("volume_annonces", VOLUME_ANNONCES_DEFAUT))))
    except (TypeError, ValueError):
        return VOLUME_ANNONCES_DEFAUT


AMPLITUDE_REVEIL = 100   # souffle d'environ -50 dB (sur 32767) : quasi inaudible, mais un vrai signal

def avec_silence(chemin, secondes):
    """Copie du wav precede d'un souffle tres faible (dans /run/user). Au boot, l'enceinte ne se
    reveille qu'en detectant un signal et mange le debut du son ; un silence numerique ne la reveille pas."""
    import struct
    import wave
    sortie = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / f"silence-{Path(chemin).name}"
    with wave.open(str(chemin)) as w:
        params, donnees = w.getparams(), w.readframes(w.getnframes())
    n = int(params.framerate * secondes) * params.nchannels
    if params.sampwidth == 2:
        preambule = struct.pack(f"<{n}h", *(random.randint(-AMPLITUDE_REVEIL, AMPLITUDE_REVEIL) for _ in range(n)))
    else:
        preambule = b"\0" * (n * params.sampwidth)
    with wave.open(str(sortie), "wb") as s:
        s.setparams(params)
        s.writeframes(preambule + donnees)
    return sortie


def jouer_annonce(chemin, cfg=None, silence=0):
    """Joue un fichier d'annonce sur l'enceinte au volume reglé, precede de `silence` secondes ;
    renvoie le processus pw-play."""
    if silence:
        try:
            chemin = avec_silence(chemin, silence)
        except Exception as e:
            print(f"silence avant l'annonce : {e}", flush=True)
    return subprocess.Popen(["pw-play", "--volume", f"{volume_annonces(cfg) / 100:.2f}", str(chemin)])


def texte_annonce(cle, cfg=None):
    cfg = lire_config() if cfg is None else cfg
    return (cfg.get("annonces", {}).get(cle) or ANNONCES_DEFAUT[cle]).strip()


def lire_json_url(url, timeout=6, **kw):
    req = urllib.request.Request(url, **kw)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        corps = r.read()
    return json.loads(corps) if corps else {}


# --- titre en cours sur les radios ----------------------------------------

# webradios Radio France -> station de l'OpenAPI (GraphQL, cle personnelle, 1000 requetes/jour)
OPENAPI = "https://openapi.radiofrance.fr/v1/graphql"
RF_OPENAPI = {
    "franceinter": "FRANCEINTER", "fip": "FIP", "fiprock": "FIP_ROCK", "fipjazz": "FIP_JAZZ",
    "fipgroove": "FIP_GROOVE", "fipworld": "FIP_WORLD", "fipnouveautes": "FIP_NOUVEAUTES",
    "fipreggae": "FIP_REGGAE", "fipelectro": "FIP_ELECTRO", "fipmetal": "FIP_METAL",
    "fippop": "FIP_POP", "fiphiphop": "FIP_HIP_HOP", "mouv": "MOUV", "franceculture": "FRANCECULTURE",
    "francemusique": "FRANCEMUSIQUE", "franceinfo": "FRANCEINFO",
}
# webradios Radio France -> identifiant livemeta, API publique utilisee sans cle ou en secours
# (verifies en decembre 2026 ; Fip Pop et Fip Hip-Hop n'y ont pas de metadonnees)
RADIOFRANCE = {
    "franceinter": 1, "fip": 7, "fiprock": 64, "fipjazz": 65, "fipgroove": 66, "fipworld": 69,
    "fipnouveautes": 70, "fipreggae": 71, "fipelectro": 74, "fipmetal": 77,
}
LATENCE_FLUX = 20   # secondes de retard approximatif du flux HLS sur le direct (Icecast : ~10 s)


class ErreurRadioFrance(Exception):
    pass


def lire_cle_rf():
    try:
        return CLE_RF.read_text().strip()
    except OSError:
        return ""


def ecrire_cle_rf(cle):
    if not cle:
        CLE_RF.unlink(missing_ok=True)
        return
    tmp = CLE_RF.with_suffix(".tmp")
    tmp.write_text(cle + "\n")
    os.chmod(tmp, 0o600)
    tmp.replace(CLE_RF)


def openapi(requete, cle=None):
    """Requete GraphQL sur l'OpenAPI Radio France ; renvoie data."""
    cle = cle or lire_cle_rf()
    if not cle:
        raise ErreurRadioFrance("pas de clé OpenAPI Radio France")
    try:
        d = lire_json_url(OPENAPI, data=json.dumps({"query": requete}).encode(),
                          headers={"Content-Type": "application/json", "X-Token": cle})
    except urllib.error.HTTPError as e:
        raise ErreurRadioFrance("clé OpenAPI refusée" if e.code in (401, 403) else f"OpenAPI : HTTP {e.code}")
    if d.get("errors"):
        raise ErreurRadioFrance(f"OpenAPI : {d['errors'][0].get('message')}")
    return d.get("data") or {}


def _slug(url_flux):
    """Nom de la station Radio France : flux HLS (stream.radiofrance.fr/fip/...) ou Icecast (icecast.radiofrance.fr/fip-...)."""
    m = re.search(r"(?:stream\.radiofrance\.fr/|icecast\.radiofrance\.fr/)([a-z]+)[/-]", url_flux)
    return m.group(1) if m else None


def infos_openapi(slug):
    """{artiste, titre, album} du titre en cours d'apres la grille des 20 dernieres minutes,
    en tenant compte du retard du flux. L'artiste peut etre vide."""
    station = RF_OPENAPI.get(slug)
    if station is None or not lire_cle_rf():
        return None
    maintenant = int(time.time()) - LATENCE_FLUX
    d = openapi(f"{{ grid(start: {maintenant - 1200}, end: {maintenant + 60}, station: {station}, includeTracks: true)"
                " { ... on TrackStep { start end track { title mainArtists performers authors albumTitle } } } }")
    for s in reversed([s for s in d.get("grid") or [] if s.get("track")]):
        if s["start"] <= maintenant <= s["end"] + 5:
            t = s["track"]
            if not t.get("title"):
                return None
            # mainArtists est parfois vide (Fip Pop) : l'interprete est alors dans performers
            artistes = t.get("mainArtists") or t.get("performers") or t.get("authors") or []
            return {"artiste": ", ".join(artistes), "titre": t["title"], "album": t.get("albumTitle") or ""}
    return None


def titre_openapi(slug):
    """(artiste, titre) pour la recherche Spotify ; None sans artiste."""
    t = infos_openapi(slug)
    return (t["artiste"], t["titre"]) if t and t["artiste"] else None


def titre_livemeta(slug):
    sid = RADIOFRANCE.get(slug)
    if sid is None:
        return None
    d = lire_json_url(f"https://api.radiofrance.fr/livemeta/pull/{sid}")
    maintenant = time.time() - LATENCE_FLUX
    for k in reversed(d["levels"][-1]["items"]):
        s = d["steps"][k]
        if s["start"] <= maintenant <= s["end"] + 5:
            artiste = s.get("authors") or s.get("performers") or ""
            if s.get("title") and artiste:
                return artiste, s["title"]
            return None
    return None


NOVA_API = "https://www.nova.fr/api/tracks"   # titres en cours de toutes les radios Nova (site nova.fr)
NOVA = {"novazz": "nova"}   # flux -> cle de l'API, quand le nom du flux ne la contient pas


def _cle_nova(url_flux):
    m = re.search(r"//[^/]*nova[^/]*/([a-z0-9-]+?)(?:-\d+)?\.(?:mp3|aac)", url_flux)
    return m and NOVA.get(m.group(1), m.group(1))


def infos_nova(url_flux):
    """{artiste, titre, visuel, album} pour une radio Nova d'apres l'API du site nova.fr.
    Titre termine depuis plus d'une minute (emission, pub) : l'emission en cours, sinon None."""
    cle = _cle_nova(url_flux)
    if not cle:
        return None
    t = lire_json_url(NOVA_API, headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"}).get(cle)
    if not t:
        return None
    fin = (t.get("played_at_epoch") or 0) + (t.get("duration") or 0)
    if t.get("title") and (not t.get("duration") or time.time() < fin + 60):
        return {"artiste": t.get("artist") or "", "titre": t["title"], "visuel": t.get("cover_url") or "", "album": ""}
    e = t.get("current_show") or {}
    if e.get("title"):
        return {"artiste": "", "titre": e["title"], "visuel": e.get("image_url") or "", "album": ""}
    return None


def titre_icy():
    """Titre ICY lu par MPD (souvent « Artiste - Titre »)."""
    r = subprocess.run(["mpc", "-f", "%artist%\t%title%", "current"], capture_output=True, text=True).stdout.strip()
    artiste, _, titre = r.partition("\t")
    if titre and not artiste and " - " in titre:
        artiste, titre = titre.split(" - ", 1)
    if artiste and titre and not titre.endswith((".aac", ".mp3")):
        return artiste.strip(), titre.strip()
    return None


def titre_radio(url_flux):
    slug = _slug(url_flux)
    if slug:
        for nom, f in (("OpenAPI", titre_openapi), ("livemeta", titre_livemeta)):
            try:
                t = f(slug)
                if t:
                    return t
            except Exception as e:
                print(f"{nom} Radio France : {e}", flush=True)
    try:
        t = infos_nova(url_flux)
        if t and t["artiste"]:
            return t["artiste"], t["titre"]
    except Exception as e:
        print(f"API Nova : {e}", flush=True)
    return titre_icy()


# --- API web Spotify -----------------------------------------------------

REDIRECT = "http://127.0.0.1:8888/callback"
SCOPES = ("playlist-read-private playlist-read-collaborative playlist-modify-public playlist-modify-private"
          " user-modify-playback-state user-read-playback-state user-library-read user-library-modify")
SCOPES_LECTURE = {"user-modify-playback-state", "user-read-playback-state"}   # triple appui en mode playlist
LIKES = "likes"   # pseudo-playlist « Titres likés » (bibliotheque, /me/tracks)
APPAREIL = "Klipsch"   # nom Spotify Connect de soloist (soloist.service)
API = "https://api.spotify.com/v1"


class ErreurSpotify(Exception):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code   # statut HTTP de l'API web, s'il y en a un


def lire_auth():
    try:
        return json.loads(AUTH.read_text())
    except Exception:
        return {}


def ecrire_auth(auth):
    # .tmp propre a chaque processus : radio-bouton, radio-admin et radio-voix
    # peuvent ecrire en meme temps (au demarrage du Pi notamment)
    BASE.mkdir(parents=True, exist_ok=True)
    tmp = AUTH.with_name(f"{AUTH.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(auth, indent=2))
        os.chmod(tmp, 0o600)
        tmp.replace(AUTH)
    finally:
        tmp.unlink(missing_ok=True)


def debut_connexion(client_id):
    """URL d'autorisation PKCE ; renvoie (url, verifier, state)."""
    verifier = secrets.token_urlsafe(64)[:96]
    defi = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(12)
    url = "https://accounts.spotify.com/authorize?" + urllib.parse.urlencode({
        "client_id": client_id, "response_type": "code", "redirect_uri": REDIRECT, "scope": SCOPES,
        "code_challenge_method": "S256", "code_challenge": defi, "state": state})
    return url, verifier, state


def _jeton(donnees):
    try:
        return lire_json_url("https://accounts.spotify.com/api/token", timeout=10,
                             data=urllib.parse.urlencode(donnees).encode(),
                             headers={"Content-Type": "application/x-www-form-urlencoded"})
    except urllib.error.HTTPError as e:
        raise ErreurSpotify(f"Spotify a refusé : {e.read().decode(errors='replace')[:200]}")


def fin_connexion(client_id, code, verifier):
    r = _jeton({"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT,
                "client_id": client_id, "code_verifier": verifier})
    auth = {"client_id": client_id, "refresh_token": r["refresh_token"], "scope": r.get("scope", ""),
            "access_token": r["access_token"], "expire": time.time() + r.get("expires_in", 3600) - 60}
    ecrire_auth(auth)
    moi = api("GET", "/me")
    auth.update(utilisateur=moi.get("id"), nom=moi.get("display_name") or moi.get("id"))
    ecrire_auth(auth)
    return auth


def jeton():
    auth = lire_auth()
    if not auth.get("refresh_token"):
        raise ErreurSpotify("Spotify n'est pas connecté (interface web)")
    if auth.get("expire", 0) > time.time():
        return auth["access_token"]
    BASE.mkdir(parents=True, exist_ok=True)
    with open(VERROU_AUTH, "w") as verrou:
        fcntl.flock(verrou, fcntl.LOCK_EX)
        return _rafraichir()


def _rafraichir():
    """Appele sous VERROU_AUTH : relit le fichier, un autre processus a pu rafraichir entre-temps."""
    auth = lire_auth()
    if not auth.get("refresh_token"):
        raise ErreurSpotify("Spotify n'est pas connecté (interface web)")
    if auth.get("expire", 0) > time.time():
        return auth["access_token"]
    r = _jeton({"grant_type": "refresh_token", "refresh_token": auth["refresh_token"], "client_id": auth["client_id"]})
    auth.update(access_token=r["access_token"], expire=time.time() + r.get("expires_in", 3600) - 60)
    if r.get("refresh_token"):   # PKCE : le jeton de rafraichissement change a chaque fois
        auth["refresh_token"] = r["refresh_token"]
    if r.get("scope"):
        auth["scope"] = r["scope"]
    ecrire_auth(auth)
    return auth["access_token"]


def api(methode, chemin, params=None, corps=None):
    url = (chemin if chemin.startswith("http") else API + chemin)
    if params:
        url += "?" + urllib.parse.urlencode(params)
    entetes = {"Authorization": f"Bearer {jeton()}"}
    data = None
    if corps is not None:
        data = json.dumps(corps).encode()
        entetes["Content-Type"] = "application/json"
    try:
        return lire_json_url(url, timeout=10, data=data, headers=entetes, method=methode)
    except urllib.error.HTTPError as e:
        raise ErreurSpotify(f"{methode} {chemin} : HTTP {e.code} {e.read().decode(errors='replace')[:200]}", e.code)
    except ValueError:
        if methode == "GET":
            raise ErreurSpotify(f"GET {chemin} : réponse illisible")
        return {}   # les commandes du lecteur repondent parfois sans JSON (shuffle : un identifiant brut)


def peut_lire():
    """La connexion Spotify autorise-t-elle a lancer la lecture (connexion faite apres l'ajout de ces droits) ?"""
    return SCOPES_LECTURE <= set(lire_auth().get("scope", "").split())


def peut_lire_likes():
    return "user-library-read" in lire_auth().get("scope", "").split()


def peut_liker():
    return "user-library-modify" in lire_auth().get("scope", "").split()


def uri_dans(objet):
    """Premiere URI spotify:track: trouvee dans un objet JSON (reponse de soloist)."""
    if isinstance(objet, str):
        return objet if objet.startswith("spotify:track:") else None
    valeurs = objet.values() if isinstance(objet, dict) else objet if isinstance(objet, list) else []
    for v in valeurs:
        u = uri_dans(v)
        if u:
            return u
    return None


def _bibliotheque(methode, uri):
    """Titres likes : /me/library (API depuis 2026), sinon l'ancienne /me/tracks."""
    try:
        return api(methode, "/me/library" + ("/contains" if methode == "GET" else ""), {"uris": uri})
    except ErreurSpotify as e:
        if e.code not in (404, 405, 410):
            raise
    return api(methode, "/me/tracks" + ("/contains" if methode == "GET" else ""), {"ids": uri.rsplit(":", 1)[-1]})


def est_like(uri):
    r = _bibliotheque("GET", uri)
    return bool(r and r[0])


def liker(uri, oui=True):
    """Ajoute le titre aux titres likes (ou l'en retire)."""
    if not peut_liker():
        raise ErreurSpotify("reconnecter Spotify dans l'interface web (droit de modifier les titres likés manquant)")
    _bibliotheque("PUT" if oui else "DELETE", uri)


def toutes_playlists():
    """« Titres likes » puis toutes les playlists de la bibliotheque (creees ou suivies), avec leur nombre de titres
    (None pour les titres likes quand la connexion Spotify n'a pas le droit de les lire)."""
    likes = api("GET", "/me/tracks", {"limit": 1}).get("total", 0) if peut_lire_likes() else None
    res, url = [{"id": LIKES, "nom": "Titres likés", "titres": likes}], "/me/playlists"
    params = {"limit": 50}
    while url and len(res) < 1000:
        page = api("GET", url, params)
        for p in page.get("items") or []:
            if p:
                total = (p.get("items") or p.get("tracks") or {}).get("total", 0)
                res.append({"id": p["id"], "nom": p.get("name") or p["id"], "titres": total})
        url, params = page.get("next"), None
    return res


def titre_au_hasard(playlist):
    """(position, uri, description) d'un titre jouable tire au hasard dans la playlist."""
    if playlist == LIKES:
        if not peut_lire_likes():
            raise ErreurSpotify("reconnecter Spotify dans l'interface web (droit de lire les titres likés manquant)")
        chemin, params = "/me/tracks", {"market": "from_token"}
    else:
        champs = "total,items(is_local,item(uri,name,type,is_playable,artists(name)),track(uri,name,type,is_playable,artists(name)))"
        chemin, params = f"/playlists/{playlist}/items", {"fields": champs, "market": "from_token"}
    total = api("GET", chemin, {"limit": 1}).get("total", 0)
    if not total:
        raise ErreurSpotify("playlist vide")
    for _ in range(8):   # on evite les fichiers locaux et les titres indisponibles
        pos = random.randrange(total)
        items = api("GET", chemin, {"limit": 1, "offset": pos, **params}).get("items") or []
        it = items[0] if items else {}
        t = it.get("item") or it.get("track") or {}
        if t.get("uri", "").startswith("spotify:track:") and not it.get("is_local") and t.get("is_playable", True):
            artiste = ", ".join(a.get("name", "") for a in t.get("artists") or [])
            return pos, t["uri"], f"{artiste} - {t.get('name', '')}"
    raise ErreurSpotify("aucun titre jouable trouvé dans la playlist")


def titres_likes_hasard(n):
    """Jusqu'a n URI de titres likes, tires au hasard (par pages de 50)."""
    total = api("GET", "/me/tracks", {"limit": 1}).get("total", 0)
    uris = []
    for debut in random.sample(range(0, total, 50), min(3, (total + 49) // 50)):
        for it in api("GET", "/me/tracks", {"limit": 50, "offset": debut}).get("items") or []:
            u = (it.get("track") or {}).get("uri", "")
            if u.startswith("spotify:track:"):
                uris.append(u)
    random.shuffle(uris)
    return uris[:n]


def appareil_klipsch():
    for d in api("GET", "/me/player/devices").get("devices") or []:
        if d.get("name") == APPAREIL and d.get("id"):
            return d["id"]
    raise ErreurSpotify(f"appareil {APPAREIL} introuvable dans Spotify")


def jouer_playlist_hasard(playlist):
    """Lance la playlist sur l'enceinte a partir d'un titre tire au hasard, puis en lecture aleatoire.
    Renvoie la description du titre."""
    if not peut_lire():
        raise ErreurSpotify("reconnecter Spotify dans l'interface web (droits de lecture manquants)")
    pos, uri, quoi = titre_au_hasard(playlist)
    appareil = appareil_klipsch()
    if playlist == LIKES:
        # titres likes : contexte « collection » de l'utilisateur, en partant du titre tire
        contexte = f"spotify:user:{lire_auth().get('utilisateur')}:collection"
        try:
            api("PUT", f"/me/player/play?device_id={appareil}", corps={"context_uri": contexte, "offset": {"uri": uri}})
        except ErreurSpotify as e:
            # secours : le titre tire suivi d'autres titres likes au hasard
            print(f"contexte titres likés refusé ({e}) : liste de titres au hasard", flush=True)
            api("PUT", f"/me/player/play?device_id={appareil}", corps={"uris": [uri] + titres_likes_hasard(49)})
    else:
        api("PUT", f"/me/player/play?device_id={appareil}",
            corps={"context_uri": f"spotify:playlist:{playlist}", "offset": {"position": pos}})
    try:
        api("PUT", f"/me/player/shuffle?state=true&device_id={appareil}", corps={})
    except Exception as e:   # la lecture est lancee : on ne la remet pas en cause
        print(f"lecture aleatoire non activee : {e}", flush=True)
    return quoi


def mes_playlists():
    """Playlists modifiables : celles de l'utilisateur et les collaboratives."""
    moi = lire_auth().get("utilisateur")
    res, url = [], "/me/playlists"
    params = {"limit": 50}
    while url and len(res) < 500:
        page = api("GET", url, params)
        for p in page.get("items") or []:
            if p and (p.get("owner", {}).get("id") == moi or p.get("collaborative")):
                res.append({"id": p["id"], "nom": p.get("name") or p["id"]})
        url, params = page.get("next"), None
    return res


def _simple(s):
    s = unicodedata.normalize("NFKD", s.casefold())
    return re.sub(r"[^a-z0-9 ]+", " ", "".join(c for c in s if not unicodedata.combining(c))).split()


def chercher(artiste, titre):
    """URI Spotify du titre, ou None. Verifie que l'artiste correspond."""
    premier_artiste = re.split(r"\s*(?:&|,| feat\.? | et | x )\s*", artiste, flags=re.I)[0]
    titre_court = re.sub(r"\s*[\(\[].*?[\)\]]", "", titre).strip() or titre
    mots = set(_simple(premier_artiste))
    for q in (f'track:"{titre_court}" artist:"{premier_artiste}"', f"{premier_artiste} {titre_court}"):
        res = api("GET", "/search", {"q": q, "type": "track", "limit": 5})
        for t in res.get("tracks", {}).get("items") or []:
            noms = set(w for a in t.get("artists", []) for w in _simple(a.get("name", "")))
            if mots and mots <= noms:
                return t["uri"], f'{t["artists"][0]["name"]} - {t["name"]}'
    return None


def dans_playlist(playlist, uri):
    url, params = f"/playlists/{playlist}/items", {"limit": 50, "fields": "next,items(item(uri),track(uri))"}
    for _ in range(40):   # 2000 titres maximum
        page = api("GET", url, params)
        for it in page.get("items") or []:
            if ((it.get("item") or it.get("track") or {}).get("uri")) == uri:
                return True
        url, params = page.get("next"), None
        if not url:
            break
    return False


def ajouter(playlist, uri):
    api("POST", f"/playlists/{playlist}/items", corps={"uris": [uri]})
