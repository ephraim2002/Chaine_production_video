"""Serveur local de l'atelier : bibliothèque standard seulement, accessible depuis cet ordinateur uniquement."""
import json, mimetypes, os, re, secrets, shutil, threading, traceback, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import donnees as D, production as P

WEB = Path(__file__).resolve().parent / "web"
MAX_FICHIER = 80 * 2**20
TYPES = {".mp4": "video/mp4", ".webp": "image/webp", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".html": "text/html; charset=utf-8", ".svg": "image/svg+xml"}
ROUTES = []


def route(methode, motif):
    def ajouter(f):
        ROUTES.append((methode, re.compile(motif.replace("<p>", "([a-z0-9-]+)").replace("<q>", "([a-z0-9-]+)").replace("<n>", r"(\d{1,3})")), f))
        return f
    return ajouter


def libre(p, q=None, quoi="modifier cette planche"):
    if P.active(p, q):
        raise D.Erreur(f"Production en cours : attendez la fin ou annulez-la avant de {quoi}.", 409)


# ---------- lecture ----------
@route("GET", "/api/etat")
def _(r):
    return {"revision": D.revision(), "travaux": P.travaux()}


@route("GET", "/api/systeme")
def _(r):
    return P.systeme("force" in r.requete)


@route("GET", "/api/projets")
def _(r):
    return {"projets": D.liste_projets(), "existant": D.travail_existant()}


@route("GET", "/api/projets/<p>")
def _(r, p):
    return D.resume_projet(p, complet=True)


@route("GET", "/api/projets/<p>/planches/<q>")
def _(r, p, q):
    return {**D.detail_planche(p, q), "devis": P.devis(p, q), "active": P.active(p, q)}


@route("GET", "/api/projets/<p>/devis")
def _(r, p):
    return P.devis(p)


@route("GET", "/api/projets/<p>/planches/<q>/devis")
def _(r, p, q):
    return P.devis(p, q)


@route("GET", "/api/travaux/(\\d+)/journal")
def _(r, i):
    return {"lignes": P.journal(int(i))}


@route("GET", "/api/projets/<p>/planches/<q>/versions/(image|clip)/<n>")
def _(r, p, q, t, n):
    return {"versions": D.liste_versions(p, q, t, int(n))}


# ---------- projets ----------
@route("POST", "/api/projets")
def _(r):
    c = r.json()
    return {"id": D.creer_projet(c.get("nom", ""), c.get("description", ""))}


@route("POST", "/api/reprendre")
def _(r):
    p, q = D.reprendre_existant(r.json().get("nom") or "Mon travail")
    return {"projet": p, "planche": q}


@route("PATCH", "/api/projets/<p>")
def _(r, p):
    D.modifier_projet(p, r.json())


@route("DELETE", "/api/projets/<p>")
def _(r, p):
    libre(p, None, "supprimer ce projet")
    D.supprimer_projet(p)


@route("POST", "/api/projets/<p>/produire")
def _(r, p):
    return {"travaux": P.produire(p, None, r.json().get("etape", "tout"))}


@route("PUT", "/api/projets/<p>/document")
def _(r, p):
    """Un document Word ou texte : une planche par « Planche N »."""
    fichier, nom = r.fichier()
    try:
        texte = D.lire_document(fichier)
        r_ = [D.creer_planche(p, titre or nom, mode, t) for titre, t, mode in D.planches_du_document(texte)]
    finally:
        fichier.unlink(missing_ok=True)
    if not r_:
        raise D.Erreur("Ce document est vide.")
    return {"planches": r_}


# ---------- planches ----------
@route("POST", "/api/projets/<p>/planches")
def _(r, p):
    c = r.json()
    return {"id": D.creer_planche(p, c.get("titre", ""), c.get("mode"), c.get("recit") or "")}


@route("PATCH", "/api/projets/<p>/planches/<q>")
def _(r, p, q):
    D.modifier_planche(p, q, r.json())


@route("DELETE", "/api/projets/<p>/planches/<q>")
def _(r, p, q):
    libre(p, q, "la supprimer")
    D.supprimer_planche(p, q)


@route("PUT", "/api/projets/<p>/planches/<q>/document")
def _(r, p, q):
    fichier, _nom = r.fichier()
    try:
        texte = D.lire_document(fichier)
    finally:
        fichier.unlink(missing_ok=True)
    return {"texte": D.aerer(texte) if D.moteur.decouper_plans(texte)[1] else texte, "planches": len(D.planches_du_document(texte))}


@route("POST", "/api/analyse")
def _(r):
    c = r.json()
    return D.analyser(str(c.get("texte", ""))[:400_000], "dessins" if c.get("mode") == "dessins" else "histoire", c.get("cases_voulues", "auto"))


@route("POST", "/api/projets/<p>/planches/<q>/produire")
def _(r, p, q):
    c = r.json()
    return {"travaux": P.produire(p, q, c.get("etape", "tout"), c.get("cible"))}


@route("PUT", "/api/projets/<p>/planches/<q>/dessins/<n>")
def _(r, p, q, n):
    libre(p, q, "changer un dessin")
    fichier, _nom = r.fichier()
    try:
        D.poser_dessin(p, q, int(n), fichier, fichier.suffix)
    finally:
        fichier.unlink(missing_ok=True)


@route("DELETE", "/api/projets/<p>/planches/<q>/dessins/<n>")
def _(r, p, q, n):
    libre(p, q, "changer un dessin")
    D.retirer_dessin(p, q, int(n))


@route("POST", "/api/projets/<p>/planches/<q>/dessins/echanger")
def _(r, p, q):
    libre(p, q, "changer un dessin")
    c = r.json()
    D.deplacer_dessin(p, q, int(c["de"]), int(c["vers"]))


# ---------- cases ----------
@route("PATCH", "/api/projets/<p>/planches/<q>/cases/<n>")
def _(r, p, q, n):
    if P.active(p, q, ("scenario",)):
        raise D.Erreur("Le scénario est en train d'être réécrit : attendez la fin.", 409)
    D.modifier_case(p, q, int(n), r.json())


@route("POST", "/api/projets/<p>/planches/<q>/cases/ordre")
def _(r, p, q):
    libre(p, q, "déplacer ou supprimer une case")
    ordre = r.json().get("ordre")
    if not isinstance(ordre, list) or not all(isinstance(n, int) for n in ordre):
        raise D.Erreur("Ordre des cases illisible.")
    D.reorganiser(p, q, ordre)


@route("PUT", "/api/projets/<p>/planches/<q>/cases/<n>/image")
def _(r, p, q, n):
    libre(p, q, "changer une image")
    fichier, _nom = r.fichier()
    try:
        D.remplacer_image(p, q, int(n), fichier, fichier.suffix)
    finally:
        fichier.unlink(missing_ok=True)


@route("POST", "/api/projets/<p>/planches/<q>/versions/(image|clip)/<n>")
def _(r, p, q, t, n):
    libre(p, q, "changer de version")
    D.remettre_version(p, q, t, int(n), r.json().get("nom"))


@route("POST", "/api/projets/<p>/planches/<q>/garder/(image|clip)/<n>")
def _(r, p, q, t, n):
    """« C'est bon comme ça » : l'auteur accepte une image ou un clip marqué « à refaire »."""
    libre(p, q, "valider une case")
    D.noter(D.dossier_planche(p, q), t, [int(n)])


@route("POST", "/api/projets/<p>/planches/<q>/garder/scenario")
def _(r, p, q):
    libre(p, q, "valider le scénario")
    D.garder_scenario(p, q)


# ---------- production ----------
@route("POST", "/api/travaux/(\\d+)/annuler")
def _(r, i):
    P.annuler(int(i))


@route("POST", "/api/travaux/nettoyer")
def _(r):
    P.nettoyer()


class Requete(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "Atelier", ""

    def log_message(self, *a):
        pass

    # ---------- entrées ----------
    def corps(self, maxi):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if not 0 <= n <= maxi:
            self.close_connection = True
            raise D.Erreur(f"Fichier trop lourd : {maxi // 2**20} Mo au maximum.", 413)
        return n

    def json(self):
        brut = self.rfile.read(self.corps(4 * 2**20))
        self.lu = True
        try:
            c = json.loads(brut or b"{}")
        except ValueError:
            raise D.Erreur("Demande illisible.")
        if not isinstance(c, dict):
            raise D.Erreur("Demande illisible.")
        return c

    def fichier(self):
        """Fichier déposé, écrit dans un endroit provisoire : (chemin, nom sans extension)."""
        n = self.corps(MAX_FICHIER)
        nom = Path(self.requete.get("nom", ["fichier"])[0].replace("\\", "/")).name
        ext = Path(nom).suffix.lower()
        if not re.fullmatch(r"\.[a-z0-9]{2,5}", ext):
            self.close_connection = True
            raise D.Erreur("Ce type de fichier n'est pas reconnu.")
        dossier = D.PROJETS / ".depot"
        dossier.mkdir(parents=True, exist_ok=True)
        cible = dossier / f"{secrets.token_hex(8)}{ext}"
        with cible.open("wb") as f:
            while n > 0 and (bout := self.rfile.read(min(n, 2**20))):
                f.write(bout)
                n -= len(bout)
        self.lu = True
        return cible, Path(nom).stem[:120] or "Sans titre"

    # ---------- sorties ----------
    def repondre(self, code, contenu, type_="application/json; charset=utf-8"):
        if not isinstance(contenu, bytes):
            contenu = json.dumps(contenu, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(contenu)))
        self.send_header("Cache-Control", "no-store")
        self.securite()
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(contenu)

    def securite(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'")

    def envoyer_fichier(self, chemin, cache=False, telecharger=None):
        """Avec les plages d'octets : sans elles, on ne peut pas avancer dans une vidéo."""
        with chemin.open("rb") as f:
            taille = os.fstat(f.fileno()).st_size
            debut, fin, code = 0, taille - 1, 200
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if m and (m[1] or m[2]) and taille:
                if m[1]:
                    debut, fin = int(m[1]), min(int(m[2]) if m[2] else fin, fin)
                else:
                    debut = max(0, taille - int(m[2]))
                code = 206
                if debut > fin:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{taille}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            self.send_response(code)
            self.send_header("Content-Type", TYPES.get(chemin.suffix.lower()) or mimetypes.guess_type(chemin.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(fin - debut + 1))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "private, max-age=31536000, immutable" if cache else "no-cache")
            if code == 206:
                self.send_header("Content-Range", f"bytes {debut}-{fin}/{taille}")
            if telecharger:
                self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{urllib.parse.quote(telecharger)}")
            self.securite()
            self.end_headers()
            if self.command == "HEAD":
                return
            f.seek(debut)
            reste = fin - debut + 1
            while reste > 0 and (bout := f.read(min(reste, 2**18))):
                self.wfile.write(bout)
                reste -= len(bout)

    # ---------- aiguillage ----------
    def autorise(self):
        """Un site ouvert dans le même navigateur ne doit pas pouvoir commander l'atelier."""
        port = self.server.server_address[1]
        hotes = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origine = self.headers.get("Origin")
        return self.headers.get("Host") in hotes and (
            self.command in ("GET", "HEAD") or origine in {f"http://{h}" for h in hotes})

    def traiter(self):
        self.lu = self.command in ("GET", "HEAD")
        url = urllib.parse.urlsplit(self.path)
        chemin, self.requete = urllib.parse.unquote(url.path), urllib.parse.parse_qs(url.query, keep_blank_values=True)
        try:
            if not self.autorise():
                raise D.Erreur("Accès refusé.", 403)
            if chemin.startswith("/api/"):
                methode = "GET" if self.command == "HEAD" else self.command
                for m, motif, f in ROUTES:
                    if m == methode and (x := motif.fullmatch(chemin)):
                        return self.repondre(200, f(self, *x.groups()) or {})
                raise D.Erreur("Adresse inconnue.", 404)
            if self.command not in ("GET", "HEAD"):
                raise D.Erreur("Adresse inconnue.", 404)
            if chemin.startswith(("/medias/", "/vignettes/")):
                return self.media(chemin)
            nom = chemin.lstrip("/") or "index.html"
            if re.fullmatch(r"[a-z0-9_-]+\.(?:html|css|js|svg)", nom) and (WEB / nom).exists():
                return self.envoyer_fichier(WEB / nom)
            raise D.Erreur("Adresse inconnue.", 404)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True        # le navigateur a changé de page
        except D.Erreur as e:
            self.close_connection = self.close_connection or not self.lu
            self.repondre(e.code, {"erreur": str(e)})
        except Exception:
            traceback.print_exc()
            self.close_connection = True
            self.repondre(500, {"erreur": "Problème inattendu dans l'atelier. Le détail est dans le terminal."})

    def media(self, chemin):
        vignette, relatif = chemin.startswith("/vignettes/"), chemin.split("/", 2)[2]
        f = (D.PROJETS / relatif).resolve()
        if not f.is_relative_to(D.PROJETS) or any(x.startswith(".") for x in f.relative_to(D.PROJETS).parts) \
                or f.suffix.lower() not in (*D.moteur.IMAGES_EXT, ".mp4") or not f.is_file():
            raise D.Erreur("Fichier introuvable.", 404)
        if vignette:
            f = D.fabriquer_vignette(f)
        nom = self.requete.get("telecharger", [None])[0]
        self.envoyer_fichier(f, cache="v" in self.requete, telecharger=re.sub(r'[/\\:*?"<>|\r\n]+', " ", nom).strip() if nom else None)

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = traiter


class Serveur(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


def ouvrir(port):
    """Démarre l'atelier. Renvoie le serveur, prêt à répondre."""
    serveur = Serveur(("127.0.0.1", port), Requete)             # échoue si l'atelier est déjà ouvert : on ne touche à rien
    D.PROJETS.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(D.PROJETS / ".depot", ignore_errors=True)     # dépôts interrompus
    P.demarrer()
    return serveur
