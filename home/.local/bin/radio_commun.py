"""Code partage par radio-bouton, radio-admin et radio-voix.

- textes par defaut des annonces systeme et nom des fichiers de voix
- titre en cours sur une radio (API livemeta de Radio France, sinon titre ICY via MPD)
- API web Spotify (OAuth PKCE) : recherche d'un titre, ajout a une playlist
"""
import base64
import hashlib
import json
import os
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

ANNONCES_DEFAUT = {
    "arret": "Radio arrêtée",
    "pret": "Radio prête",
    "extinction": "Extinction",
    "ajout_ok": "Ajouté à la playlist",
    "ajout_deja": "Déjà dans la playlist",
    "ajout_echec": "Titre non trouvé",
}
ANNONCES_LIBELLES = {
    "arret": "Arrêt (maintien 1 s)",
    "pret": "Démarrage du Pi",
    "extinction": "Extinction (maintien 5 s)",
    "ajout_ok": "Double appui : titre ajouté",
    "ajout_deja": "Double appui : déjà présent",
    "ajout_echec": "Double appui : titre non trouvé",
}


def voix_texte(texte):
    """Fichier d'annonce : sha1 du texte lu, 12 caracteres (meme calcul dans radio-voix)."""
    return f"st-{hashlib.sha1(texte.strip().encode()).hexdigest()[:12]}.wav"


def lire_config():
    try:
        return json.loads(CONFIG.read_text())
    except Exception:
        return {}


def texte_annonce(cle, cfg=None):
    cfg = lire_config() if cfg is None else cfg
    return (cfg.get("annonces", {}).get(cle) or ANNONCES_DEFAUT[cle]).strip()


def lire_json_url(url, timeout=6, **kw):
    req = urllib.request.Request(url, **kw)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        corps = r.read()
    return json.loads(corps) if corps else {}


# --- titre en cours sur les radios ----------------------------------------

# webradios Radio France -> identifiant livemeta (verifies en decembre 2026 ;
# Fip Pop et Fip Hip-Hop n'ont pas de metadonnees publiques)
RADIOFRANCE = {
    "franceinter": 1, "fip": 7, "fiprock": 64, "fipjazz": 65, "fipgroove": 66, "fipworld": 69,
    "fipnouveautes": 70, "fipreggae": 71, "fipelectro": 74, "fipmetal": 77,
}
LATENCE_FLUX = 10   # secondes de retard approximatif du flux sur le direct


def titre_radiofrance(url_flux):
    m = re.search(r"icecast\.radiofrance\.fr/([a-z]+)-", url_flux)
    sid = RADIOFRANCE.get(m.group(1)) if m else None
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
    try:
        t = titre_radiofrance(url_flux)
        if t:
            return t
    except Exception as e:
        print(f"livemeta Radio France : {e}", flush=True)
    return titre_icy()


# --- API web Spotify -----------------------------------------------------

REDIRECT = "http://127.0.0.1:8888/callback"
SCOPES = "playlist-read-private playlist-read-collaborative playlist-modify-public playlist-modify-private"
API = "https://api.spotify.com/v1"


class ErreurSpotify(Exception):
    pass


def lire_auth():
    try:
        return json.loads(AUTH.read_text())
    except Exception:
        return {}


def ecrire_auth(auth):
    tmp = AUTH.with_suffix(".tmp")
    tmp.write_text(json.dumps(auth, indent=2))
    os.chmod(tmp, 0o600)
    tmp.replace(AUTH)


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
    auth = {"client_id": client_id, "refresh_token": r["refresh_token"],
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
    r = _jeton({"grant_type": "refresh_token", "refresh_token": auth["refresh_token"], "client_id": auth["client_id"]})
    auth.update(access_token=r["access_token"], expire=time.time() + r.get("expires_in", 3600) - 60)
    if r.get("refresh_token"):   # PKCE : le jeton de rafraichissement change a chaque fois
        auth["refresh_token"] = r["refresh_token"]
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
        raise ErreurSpotify(f"{methode} {chemin} : HTTP {e.code} {e.read().decode(errors='replace')[:200]}")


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
