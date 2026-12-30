"""Projets, planches et cases, rangés dans des dossiers lisibles.

projets/<projet>/projet.json                      nom, ordre des planches, réglages, personnages
projets/<projet>/film.mp4                         film complet
projets/<projet>/planches/<planche>/planche.json  titre, mode, suivi de ce qui est à jour
                                    recit.txt     le texte de l'auteur
                                    plans/        ses dessins (mode « dessins »)
                                    sortie/       scenario.json, case_01.png, clip_01.mp4, film.mp4
                                    sortie/versions/  anciennes images, anciens clips, anciens scénarios
projets/.corbeille/                               tout ce qui est supprimé
"""
import contextlib, hashlib, io, json, os, re, secrets, shutil, subprocess, threading, time, unicodedata
from pathlib import Path

import bd_animee as moteur

RACINE = Path(moteur.__file__).resolve().parent
PROJETS = Path(os.environ.get("BD_PROJETS") or RACINE / "projets").resolve()
CORBEILLE = PROJETS / ".corbeille"
VIGNETTES = PROJETS / ".vignettes"
VERROU = threading.RLock()
IDENT = re.compile(r"[a-z0-9][a-z0-9-]{0,60}")
MODES = ("histoire", "dessins")
REGLAGES = {"style_histoire": moteur.STYLE_HISTOIRE, "style_dessins": moteur.STYLE,
            "teint": moteur.TEINT, "voix_narrateur": moteur.VOIX_NARRATEUR}
SECTIONS = ("Style", "Scene", "Characters", "Action", "Camera", "Dialogue", "Audio")

_revision = 0


class Erreur(Exception):
    """Problème à expliquer à l'utilisateur."""
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def revision():
    return _revision


def change():
    global _revision
    _revision += 1


# ---------- fichiers ----------
def lire(chemin, defaut=None):
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return defaut
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise Erreur(f"Le fichier {chemin} est abîmé. Corrigez-le ou restaurez une copie.", 500)


def ecrire_texte(chemin, texte):
    """Écrit d'un seul coup : une coupure de courant ne laisse pas un fichier à moitié écrit."""
    chemin.parent.mkdir(parents=True, exist_ok=True)
    tmp = chemin.with_name(f".{chemin.name}.{secrets.token_hex(4)}")
    tmp.write_text(texte, encoding="utf-8")
    os.replace(tmp, chemin)


def ecrire(chemin, donnees):
    ecrire_texte(chemin, json.dumps(donnees, ensure_ascii=False, indent=2))


def identifiant(nom):
    base = unicodedata.normalize("NFKD", nom).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")[:40].strip("-") or "sans-titre"
    return f"{base}-{secrets.token_hex(2)}"


def empreinte(*valeurs):
    return hashlib.sha1(json.dumps(valeurs, ensure_ascii=False).encode()).hexdigest()[:16]


def marque(chemin):
    """Change dès que le fichier change."""
    if not chemin or not Path(chemin).exists():
        return None
    s = Path(chemin).stat()
    return f"{s.st_size}-{s.st_mtime_ns}"


def jeter(chemin):
    CORBEILLE.mkdir(parents=True, exist_ok=True)
    shutil.move(str(chemin), str(CORBEILLE / f"{time.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(2)}_{chemin.name}"))


def texte_court(valeur, champ, maxi=200, vide=False):
    if not isinstance(valeur, str):
        raise Erreur(f"{champ} : un texte est attendu.")
    valeur = " ".join(valeur.split())
    if not valeur and not vide:
        raise Erreur(f"{champ} : écrivez au moins un mot.")
    return valeur[:maxi]


# ---------- chemins ----------
def dossier_projet(p):
    if not IDENT.fullmatch(p or "") or not (PROJETS / p / "projet.json").exists():
        raise Erreur("Ce projet n'existe pas ou plus.", 404)
    return PROJETS / p


def dossier_planche(p, q):
    d = dossier_projet(p) / "planches" / (q or "")
    if not IDENT.fullmatch(q or "") or not (d / "planche.json").exists():
        raise Erreur("Cette planche n'existe pas ou plus.", 404)
    return d


def adresse(chemin):
    """Adresse d'un fichier pour le navigateur ; elle change avec le fichier, pour ne jamais montrer l'ancien."""
    if not chemin or not chemin.exists():
        return None
    return f"/medias/{chemin.relative_to(PROJETS).as_posix()}?v={marque(chemin)}"


# ---------- projets ----------
def lire_projet(p):
    return lire(dossier_projet(p) / "projet.json")


def ids_planches(p, projet=None):
    """Planches dans l'ordre choisi ; un dossier ajouté à la main arrive à la fin."""
    projet = projet or lire_projet(p)
    racine = dossier_projet(p) / "planches"
    presentes = sorted(d.name for d in racine.iterdir() if (d / "planche.json").exists()) if racine.exists() else []
    ordre = [q for q in projet.get("ordre", []) if q in presentes]
    return ordre + [q for q in presentes if q not in ordre]


def creer_projet(nom, description=""):
    nom = texte_court(nom, "Nom du projet", 80)
    p = identifiant(nom)
    ecrire(PROJETS / p / "projet.json", {"nom": nom, "description": texte_court(description or "", "Description", 400, True),
                                         "creation": time.time(), "ordre": [], "reglages": {}, "personnages": {}})
    change()
    return p


def modifier_projet(p, champs):
    with VERROU:
        projet = lire_projet(p)
        if "nom" in champs:
            projet["nom"] = texte_court(champs["nom"], "Nom du projet", 80)
        if "description" in champs:
            projet["description"] = texte_court(champs["description"], "Description", 400, True)
        if "ordre" in champs:
            if sorted(champs["ordre"]) != sorted(ids_planches(p, projet)):
                raise Erreur("L'ordre des planches a changé entre-temps. Rechargez la page.", 409)
            projet["ordre"] = champs["ordre"]
        if "reglages" in champs:
            for k, v in champs["reglages"].items():
                if k not in REGLAGES:
                    raise Erreur(f"Réglage inconnu : {k}")
                v = texte_court(v, "Réglage", 900, True)
                if v and v != REGLAGES[k]:
                    projet["reglages"][k] = v
                else:
                    projet["reglages"].pop(k, None)
        if "personnages" in champs:
            projet["personnages"] = {
                texte_court(n, "Nom du personnage", 60): {
                    k: texte_court(f.get(k) or "", k, 500, True) for k in ("genre", "anglais", "apparence", "voix") if f.get(k)}
                for n, f in champs["personnages"].items()}
        ecrire(dossier_projet(p) / "projet.json", projet)
    change()


def supprimer_projet(p):
    with VERROU:
        jeter(dossier_projet(p))
    change()


def film_projet(p):
    """Film complet du projet et son état."""
    chemin, projet = dossier_projet(p) / "film.mp4", lire_projet(p)
    films = [dossier_planche(p, q) / "sortie/film.mp4" for q in ids_planches(p, projet)]
    films = [f for f in films if f.exists()]
    etat = "absent" if not chemin.exists() else (
        "ok" if projet.get("film") == empreinte([marque(f) for f in films]) else "perime")
    return {"etat": etat, "url": adresse(chemin), "planches": len(films)}


def resume_projet(p, complet=False):
    projet = lire_projet(p)
    planches = [resume_planche(p, q) for q in ids_planches(p, projet)]
    r = {"id": p, "nom": projet["nom"], "description": projet.get("description", ""), "creation": projet.get("creation", 0),
         "planches": planches, "duree": sum(x["duree"] for x in planches),
         "couverture": next((x["couverture"] for x in planches if x["couverture"]), None), "film": film_projet(p)}
    if complet:
        r["reglages"] = {**REGLAGES, **projet.get("reglages", {})}
        r["reglages_defaut"] = REGLAGES
        r["personnages"] = projet.get("personnages", {})
    return r


def liste_projets():
    if not PROJETS.exists():
        return []
    r = [resume_projet(d.name) for d in PROJETS.iterdir() if IDENT.fullmatch(d.name) and (d / "projet.json").exists()]
    return sorted(r, key=lambda x: -x["creation"])


# ---------- planches ----------
def creer_planche(p, titre, mode, recit=""):
    if mode not in MODES:
        raise Erreur("Choisissez : à partir d'un récit, ou à partir de vos dessins.")
    titre = texte_court(titre, "Titre de la planche", 120)
    with VERROU:
        projet, q = lire_projet(p), identifiant(titre)
        d = dossier_projet(p) / "planches" / q
        for sous in ("plans", "sortie"):
            (d / sous).mkdir(parents=True)
        ecrire(d / "planche.json", {"titre": titre, "mode": mode, "cases_voulues": "auto", "creation": time.time(), "suivi": {}})
        ecrire_texte(d / "recit.txt", recit)
        projet["ordre"] = ids_planches(p, projet)
        ecrire(dossier_projet(p) / "projet.json", projet)
    change()
    return q


def lire_recit(d):
    f = d / "recit.txt"
    return f.read_text(encoding="utf-8") if f.exists() else ""


def lire_scenario(d):
    cases = lire(d / "sortie/scenario.json", [])
    return cases if isinstance(cases, list) else []


def modifier_planche(p, q, champs):
    with VERROU:
        d = dossier_planche(p, q)
        planche = lire(d / "planche.json")
        if "titre" in champs:
            planche["titre"] = texte_court(champs["titre"], "Titre de la planche", 120)
        if "mode" in champs and champs["mode"] != planche["mode"]:
            if champs["mode"] not in MODES:
                raise Erreur("Mode inconnu.")
            if lire_scenario(d):
                raise Erreur("Cette planche a déjà un scénario : créez une nouvelle planche pour changer de mode.")
            planche["mode"] = champs["mode"]
        if "cases_voulues" in champs:
            v = str(champs["cases_voulues"])
            if v != "auto" and not (v.isdigit() and 1 <= int(v) <= moteur.CASES_MAX):
                raise Erreur(f"Nombre de cases : entre 1 et {moteur.CASES_MAX}, ou automatique.")
            planche["cases_voulues"] = v
        if "recit" in champs:
            if not isinstance(champs["recit"], str) or len(champs["recit"]) > 400_000:
                raise Erreur("Ce récit est trop long.")
            ecrire_texte(d / "recit.txt", champs["recit"].replace("\r\n", "\n"))
        ecrire(d / "planche.json", planche)
    change()


def supprimer_planche(p, q):
    with VERROU:
        jeter(dossier_planche(p, q))
    change()


def signature_recit(d, planche):
    return empreinte(" ".join(lire_recit(d).split()), planche.get("cases_voulues", "auto") if planche["mode"] == "histoire" else "")


def image_de(d, planche, case):
    """Image d'une case : le dessin de l'auteur, ou l'image générée."""
    dossier = d / ("plans" if case.get("image_fournie") else "sortie")
    n = case.get("plan_image", case["case"])
    noms = [f"plan_{n}", f"plan_{n:02d}"] if case.get("image_fournie") else [f"case_{n:02d}"]
    return next((dossier / f"{nom}{x}" for nom in noms for x in moteur.IMAGES_EXT if (dossier / f"{nom}{x}").exists()), None)


def signatures(d, planche, cases, i):
    """(signature de l'image, signature du clip) : tout ce dont ils dépendent."""
    c, image = cases[i], image_de(d, planche, cases[i])
    depart = [marque(image)]
    if c.get("suite") and i:        # part de la dernière image du clip précédent
        depart.append(marque(d / f"sortie/clip_{c['case'] - 1:02d}.mp4"))
    return empreinte(c.get("image")), empreinte(c.get("video") or c.get("mouvement"), c.get("duree"), depart)


def etat_cases(d, planche, cases=None):
    """[(état de l'image, état du clip)] ; états : absent, ok, perime."""
    cases, suivi, r = lire_scenario(d) if cases is None else cases, planche.get("suivi", {}), []
    for i, c in enumerate(cases):
        n, (si, sc) = str(c["case"]), signatures(d, planche, cases, i)
        image, clip = image_de(d, planche, c), d / f"sortie/clip_{c['case']:02d}.mp4"
        ei = "absent" if not image else "ok" if c.get("image_fournie") or suivi.get("image", {}).get(n) == si else "perime"
        ec = "absent" if not clip.exists() else "ok" if suivi.get("clip", {}).get(n) == sc else "perime"
        r.append((ei, ec))
    return r


def signature_film(d, cases):
    return empreinte([marque(d / f"sortie/clip_{c['case']:02d}.mp4") for c in cases])


def noter(d, quoi, numeros=None, cases=None):
    """Note que l'image, le clip, le film ou le scénario vient d'être fait avec ce contenu.
    cases : le scénario réellement utilisé, si l'auteur a pu le modifier pendant la production."""
    with VERROU:
        planche, cases = lire(d / "planche.json"), cases or lire_scenario(d)
        suivi = planche.setdefault("suivi", {})
        if quoi == "scenario":
            planche["suivi"] = {"scenario": signature_recit(d, planche)}
        elif quoi == "film":
            suivi["film"] = signature_film(d, cases)
        else:
            for i, c in enumerate(cases):
                if numeros is None or c["case"] in numeros:
                    suivi.setdefault(quoi, {})[str(c["case"])] = signatures(d, planche, cases, i)[0 if quoi == "image" else 1]
        ecrire(d / "planche.json", planche)
    change()


def garder_scenario(p, q):
    """L'auteur a retouché son récit mais garde le scénario tel quel."""
    with VERROU:
        d = dossier_planche(p, q)
        planche = lire(d / "planche.json")
        planche.setdefault("suivi", {})["scenario"] = signature_recit(d, planche)
        ecrire(d / "planche.json", planche)
    change()


_durees_reelles = {}


def duree_reelle(f):
    """Durée exacte d'un clip, mesurée une seule fois."""
    if not f.exists():
        return None
    cle = (str(f), marque(f))
    if cle not in _durees_reelles:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)],
                           capture_output=True, text=True).stdout.strip()
        _durees_reelles[cle] = float(r) if re.fullmatch(r"[\d.]+", r) else None
    return _durees_reelles[cle]


def resume_planche(p, q):
    d = dossier_planche(p, q)
    planche, recit = lire(d / "planche.json"), lire_recit(d)
    cases = lire_scenario(d)
    etats, film = etat_cases(d, planche, cases), d / "sortie/film.mp4"
    images = [image_de(d, planche, c) for c in cases]
    couverture = next((i for i in images if i), None) or next(iter(sorted((d / "plans").glob("plan_*"))), None)
    clips_ok = bool(cases) and all(c == "ok" for _, c in etats)
    return {
        "id": q, "projet": p, "titre": planche["titre"], "mode": planche["mode"], "cases_voulues": planche.get("cases_voulues", "auto"),
        "recit": bool(recit.strip()), "nb_cases": len(cases), "duree": sum(c.get("duree", 5) for c in cases),
        "couverture": vignette(couverture), "film_url": adresse(film),
        "scenario": "absent" if not cases else "ok" if planche.get("suivi", {}).get("scenario") == signature_recit(d, planche) else "perime",
        "images": {e: sum(x == e for x, _ in etats) for e in ("absent", "ok", "perime")},
        "clips": {e: sum(x == e for _, x in etats) for e in ("absent", "ok", "perime")},
        "film": "absent" if not film.exists() else
                "ok" if clips_ok and planche.get("suivi", {}).get("film") == signature_film(d, cases) else "perime"}


def detail_planche(p, q):
    d = dossier_planche(p, q)
    planche, cases = lire(d / "planche.json"), lire_scenario(d)
    r = resume_planche(p, q)
    r["texte"] = lire_recit(d)
    r["cases"] = []
    for i, (c, (ei, ec)) in enumerate(zip(cases, etat_cases(d, planche, cases))):
        n, image = c["case"], image_de(d, planche, c)
        texte = c.get("video") or c.get("mouvement") or ""
        r["cases"].append({
            "n": n, "titre": c.get("plan") or c.get("titre") or f"Case {n}", "duree": c.get("duree", 5), "suite": bool(c.get("suite") and i),
            "plan": c.get("plan_image", n) if c.get("image_fournie") else None, "dialogue": repliques(c), "image_prompt": c.get("image", ""),
            "sections": decouper_sections(texte), "video_brut": texte, "paroles": paroles(texte),
            "duree_conseillee": duree_conseillee(texte),
            "image": {"etat": ei, "url": adresse(image), "vignette": vignette(image), "versions": len(versions(d, "image", n))},
            "clip": {"etat": ec, "duree": duree_reelle(d / f"sortie/clip_{n:02d}.mp4"), "url": adresse(d / f"sortie/clip_{n:02d}.mp4"), "versions": len(versions(d, "clip", n))}})
    r["dessins"] = etat_dessins(d, planche) if planche["mode"] == "dessins" else None
    return r


# ---------- lecture du récit, sans modèle ----------
def analyser(texte, mode, voulues="auto"):
    """Ce que le moteur comprend du texte : cases, durée, voix, problèmes."""
    if not texte.strip():
        return {"vide": True}
    if mode == "histoire":
        notes = io.StringIO()
        with contextlib.redirect_stdout(notes):
            recit = moteur.sans_notes(texte)
        phrases = moteur.lire_recit(recit)
        mots = sum(len(x["texte"].split()) for x in phrases)
        if not phrases:
            return {"vide": True, "alertes": ["Aucune phrase à raconter : terminez vos phrases par un point."]}
        voulu = int(voulues) if str(voulues).isdigit() and int(voulues) < len(phrases) else None
        groupes = moteur.grouper(phrases, voulu, moteur.CASES_MAX)
        alertes = [] if groupes else [
            f"Le récit est trop long pour {voulu or moteur.CASES_MAX} cases : il sera résumé et des passages seront perdus. "
            + ("Choisissez « automatique » pour tout raconter." if voulu else "Répartissez-le sur plusieurs planches.")]
        ecartees = [l.split(":", 1)[1].strip() for l in notes.getvalue().splitlines() if ":" in l]
        nb = len(groupes) if groupes else voulu or moteur.CASES_MAX
        return {"mots": mots, "clips": nb, "duree": sum(map(moteur.duree_case, groupes)) if groupes else nb * 8,
                "voix": [], "paroles": sum(x["cite"] for x in phrases), "alertes": alertes, "ecartees": ecartees,
                "cases": [" ".join(x["texte"] for x in g) for g in groupes or []]}
    propre = "\n".join(l.strip() for l in texte.splitlines() if l.strip())
    blocs, bon = moteur.decouper_plans(propre)
    if not bon:
        return {"clips": 0, "duree": 0, "plans": [], "voix": [], "cases": [], "alertes": [
            "Aucun titre « Plan 1 », « Plan 2 »… reconnu, ou un numéro est en double. Commencez chaque plan par « Plan 1 : titre »."]}
    plans, voix, alertes = [], {}, []
    for n, (_, bloc) in enumerate(blocs, 1):
        dits = moteur.repliques_document(bloc)
        clips = moteur.clips_du_plan(dits)
        for qui, dit in dits:
            voix[qui] = voix.get(qui, 0) + len(dit.split())
        duree = sum(moteur.duree_parole(sum(len(x["texte"].split()) for x in c), max(1, len(moteur.tours_de_parole(c)))) if c else 5
                    for c in clips)
        titre = bloc.splitlines()[0].rstrip(" :")
        plans.append({"n": n, "titre": titre, "clips": len(clips), "duree": duree, "repliques": len(dits)})
        if not dits:
            alertes.append(f"{titre[:60]} : personne ne parle. Ajoutez « Cartouche : » ou « Nom : » si c'est un oubli.")
    return {"mots": sum(voix.values()), "clips": sum(x["clips"] for x in plans), "duree": sum(x["duree"] for x in plans), "plans": plans,
            "voix": [{"nom": "Narrateur" if n == "Narrator" else n, "mots": m} for n, m in voix.items()], "alertes": alertes, "ecartees": []}


def lire_document(chemin):
    """Texte d'un .docx ou d'un .txt déposé par l'utilisateur."""
    try:
        if chemin.suffix.lower() == ".txt":
            brut = chemin.read_bytes()
            try:
                return brut.decode("utf-8-sig")
            except UnicodeDecodeError:
                return brut.decode("cp1252", "replace")
        if chemin.suffix.lower() != ".docx":
            raise Erreur("Choisissez un fichier .docx ou .txt.")
        return moteur.lire_docx(chemin)
    except SystemExit as e:             # le moteur s'arrête avec un message clair
        raise Erreur(str(e))
    except Erreur:
        raise
    except Exception:
        raise Erreur("Ce document est illisible. Ouvrez-le dans Word ou LibreOffice, puis enregistrez-le de nouveau en .docx.")


def aerer(texte):
    """Une ligne vide avant chaque plan : plus agréable à relire dans l'éditeur."""
    return re.sub(r"\n+(?=\s*(?:plan|planche|shot|case|page)\s*n?°?\s*0*\d+\b)", "\n\n", texte, flags=re.I)


def planches_du_document(texte):
    """[(titre, texte, mode)] : une planche par titre « Planche N », sinon une seule."""
    morceaux, courant = [], []
    for ligne in texte.splitlines():
        if moteur.PLANCHE.match(ligne) and any(moteur.PLAN.match(l) for l in courant):
            morceaux.append(courant)
            courant = []
        courant.append(ligne)
    morceaux.append(courant)
    r = []
    for m in morceaux:
        t = "\n".join(m).strip()
        if not t:
            continue
        dessins = any(moteur.PLAN.match(l) for l in m)
        titre = next((l.strip() for l in m if moteur.PLANCHE.match(l)), "")
        r.append((titre[:120], aerer(t) if dessins else t, "dessins" if dessins else "histoire"))
    return r


# ---------- dessins de l'auteur ----------
def etat_dessins(d, planche):
    """Un emplacement par plan du récit, avec le dessin déposé."""
    plans = analyser(lire_recit(d), "dessins").get("plans") or []
    titres = {x["n"]: x["titre"] for x in plans}
    fichiers = {}
    for f in sorted((d / "plans").glob("plan_*")):
        m = re.fullmatch(r"plan_0*(\d+)", f.stem)
        if m and f.suffix.lower() in moteur.IMAGES_EXT:
            fichiers[int(m.group(1))] = f
    r = []
    cible = moteur.taille_video() or (1024, 576)
    for n in sorted(set(titres) | set(fichiers)):
        f = fichiers.get(n)
        taille = taille_image(f) if f else None
        r.append({"n": n, "titre": titres.get(n), "url": adresse(f), "vignette": vignette(f), "taille": taille,
                  "recadre": bool(taille and abs(taille[0] * cible[1] / (taille[1] * cible[0]) - 1) > 0.08)})
    return r


_tailles = {}


def taille_image(f):
    cle = (str(f), marque(f))
    if cle not in _tailles:
        try:
            _tailles[cle] = moteur.taille_image(f)
        except Exception:
            _tailles[cle] = None
    return _tailles[cle]


def verifier_image(chemin):
    r = subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(chemin), "-frames:v", "1", "-f", "null", "-"], capture_output=True)
    if r.returncode:                    # on la décode vraiment : l'extension ne prouve rien
        raise Erreur("Ce fichier n'est pas une image lisible. Utilisez PNG, JPG ou WebP.")


def poser_dessin(p, q, n, fichier, extension):
    """Range un dessin à l'emplacement du plan n ; le précédent va à la corbeille."""
    if extension not in moteur.IMAGES_EXT:
        raise Erreur("Utilisez une image PNG, JPG ou WebP.")
    if not 1 <= n <= 999:
        raise Erreur("Numéro de plan impossible.")
    verifier_image(fichier)
    with VERROU:
        d = dossier_planche(p, q)
        retirer_dessin(p, q, n)
        shutil.move(str(fichier), str(d / f"plans/plan_{n}{extension}"))
    change()


def retirer_dessin(p, q, n):
    with VERROU:
        d = dossier_planche(p, q)
        for f in (d / "plans").glob("plan_*"):
            if re.fullmatch(rf"plan_0*{n}", f.stem):
                jeter(f)
    change()


def deplacer_dessin(p, q, de, vers):
    """Échange deux dessins."""
    with VERROU:
        d = dossier_planche(p, q)
        def trouver(n):
            return [f for f in (d / "plans").glob("plan_*") if re.fullmatch(rf"plan_0*{n}", f.stem)]
        a, b = trouver(de), trouver(vers)
        provisoires = [(f.rename(f.with_name(f".{f.name}")), vers) for f in a] + [(f.rename(f.with_name(f".{f.name}")), de) for f in b]
        for f, n in provisoires:
            f.rename(f.with_name(f"plan_{n}{f.suffix}"))
    change()


def vignette(f, largeur=640):
    """Petite copie JPEG : les dessins d'origine pèsent plusieurs Mo."""
    if not f or not Path(f).exists():
        return None
    return f"/vignettes/{Path(f).relative_to(PROJETS).as_posix()}?v={marque(f)}"


def fabriquer_vignette(f, largeur=640):
    cible = VIGNETTES / f"{empreinte(str(f), marque(f), largeur)}.jpg"
    if not cible.exists():
        VIGNETTES.mkdir(parents=True, exist_ok=True)
        tmp = cible.with_name(f"{cible.stem}.{secrets.token_hex(3)}.jpg")
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(f), "-vf", f"scale='min({largeur},iw)':-2", "-frames:v", "1",
                            "-q:v", "4", str(tmp)], capture_output=True)
        if r.returncode:
            return f
        os.replace(tmp, cible)
    return cible


# ---------- cases ----------
def decouper_sections(texte):
    """{Scene: ..., Action: ...} ou None si le texte n'a pas la forme écrite par le moteur."""
    bouts = re.split(rf"(?:^|\n\n)({'|'.join(SECTIONS)}): ", texte)
    if bouts[0].strip() or len(bouts) < 5:
        return None
    noms = bouts[1::2]
    return dict(zip(noms, bouts[2::2])) if len(set(noms)) == len(noms) else None


def assembler_sections(s):
    return "\n\n".join(f"{n}: {s[n].strip()}" for n in SECTIONS if n in s)


DIT = re.compile(r'^(.*?)\s*says in ([^:"\n]+): "(.*)"\s*$', re.M)


def paroles(texte):
    """[{qui, langue, texte}] : ce qui sera réellement dit dans le clip."""
    s = decouper_sections(texte)
    r = []
    for debut, langue, dit in DIT.findall(s.get("Dialogue", "") if s else texte):
        narrateur = "off-screen narrator" in debut
        r.append({"qui": "Narrateur" if narrateur else re.split(r"[,(]", debut)[0].strip(), "narrateur": narrateur,
                  "langue": "mooré" if langue.startswith("Moor") else "français", "texte": dit})
    return r


def repliques(case):
    """Paroles avec les noms français du dialogue quand les deux listes se correspondent."""
    dites = paroles(case.get("video") or case.get("mouvement") or "")
    noms = [l.split(" : ", 1)[0] for l in (case.get("dialogue") or "").splitlines() if " : " in l]
    if len(noms) == len(dites):
        for x, n in zip(dites, noms):
            if not x["narrateur"]:
                x["qui"] = n
    return dites


def duree_conseillee(texte):
    dites = paroles(texte)
    return moteur.duree_parole(sum(len(x["texte"].split()) for x in dites), len(dites)) if dites else None


def modifier_case(p, q, n, champs):
    with VERROU:
        d = dossier_planche(p, q)
        cases = lire_scenario(d)
        c = next((x for x in cases if x["case"] == n), None)
        if not c:
            raise Erreur("Cette case n'existe plus.", 404)
        cle = "video" if "video" in c or "mouvement" not in c else "mouvement"
        if "duree" in champs:
            v = champs["duree"]
            if not isinstance(v, int) or not moteur.DUREE_MIN <= v <= moteur.DUREE_MAX:
                raise Erreur(f"La durée d'un clip va de {moteur.DUREE_MIN} à {moteur.DUREE_MAX} secondes.")
            c["duree"] = v
        if isinstance(champs.get("image"), str) and champs["image"].strip():
            c["image"] = champs["image"].strip()
        if isinstance(champs.get("video"), str) and champs["video"].strip():
            c[cle] = champs["video"].strip()
        if champs.get("sections"):
            s = decouper_sections(c[cle])
            if not s:
                raise Erreur("Ce texte a été modifié à la main : corrigez-le dans la vue complète.")
            for k, v in champs["sections"].items():
                if k in s and k != "Dialogue" and isinstance(v, str) and v.strip():
                    # une ligne vide suivie de « Camera: » serait prise pour une nouvelle section
                    s[k] = re.sub(r"\n{2,}", "\n", v.strip())
            c[cle] = assembler_sections(s)
        if "paroles" in champs:
            avant, nouveaux = repliques(c), champs["paroles"]
            if len(avant) != len(nouveaux) or not all(isinstance(x, str) and x.strip() for x in nouveaux):
                raise Erreur("Chaque réplique doit garder au moins un mot.")
            # des guillemets droits fermeraient la réplique trop tôt
            nouveaux = [" ".join(re.sub(r'"([^"]*)"', r"« \1 »", x).replace('"', "").split()) for x in nouveaux]
            suite = iter(nouveaux)
            c[cle] = DIT.sub(lambda m: f'{m[1]} says in {m[2]}: "{next(suite)}"', c[cle])
            c["dialogue"] = "\n".join(f"{x['qui']} : {t}" for x, t in zip(avant, nouveaux))
        ecrire(d / "sortie/scenario.json", cases)
    change()


def reorganiser(p, q, ordre):
    """Nouvel ordre des cases (anciens numéros). Une case absente de la liste est supprimée ; ses fichiers vont à la corbeille."""
    with VERROU:
        d = dossier_planche(p, q)
        planche, cases = lire(d / "planche.json"), lire_scenario(d)
        par_numero = {c["case"]: c for c in cases}
        if len(set(ordre)) != len(ordre) or not set(ordre) <= set(par_numero) or not ordre:
            raise Erreur("Une planche garde au moins une case. Rechargez la page si l'ordre a changé.")
        s, suivi = d / "sortie", planche.get("suivi", {})
        etats = {c["case"]: e for c, e in zip(cases, etat_cases(d, planche, cases))}
        versions_dir, fichiers = s / "versions", []
        for n in par_numero:
            genere = not par_numero[n].get("image_fournie")
            for f in [s / f"clip_{n:02d}.mp4"] + ([s / f"case_{n:02d}{x}" for x in moteur.IMAGES_EXT] if genere else []):
                if f.exists():
                    fichiers.append((n, f))
            if versions_dir.exists():
                fichiers += [(n, f) for t in ("clip", "case") for f in versions_dir.glob(f"{t}_{n:02d}__*")]
        nouveau = {ancien: i for i, ancien in enumerate(ordre, 1)}
        attente = []
        for n, f in fichiers:
            if n not in nouveau:
                jeter(f)
            else:
                tmp = f.rename(f.with_name(f".deplace_{f.name}"))
                attente.append((tmp, f.with_name(re.sub(r"^(clip|case)_\d+", rf"\g<1>_{nouveau[n]:02d}", f.name))))
        for tmp, cible in attente:
            tmp.rename(cible)
        resultat, precedent = [], None
        for i, ancien in enumerate(ordre, 1):
            c = par_numero[ancien]
            c["case"] = i
            if c.get("suite") and (precedent is None or precedent.get("plan_image") != c.get("plan_image")):
                c["suite"] = False
            resultat.append(c)
            precedent = c
        ecrire(s / "scenario.json", resultat)
        # ce qui était à jour le reste, sauf un clip qui enchaînait sur un autre voisin
        for quoi, rang in (("image", 0), ("clip", 1)):
            suivi[quoi] = {}
        for i, c in enumerate(resultat):
            ancien, sig = ordre[i], signatures(d, planche, resultat, i)
            voisin_garde = not c.get("suite") or (i and ordre[i - 1] == ancien - 1)
            if etats[ancien][0] == "ok":
                suivi["image"][str(i + 1)] = sig[0]
            if etats[ancien][1] == "ok" and voisin_garde:
                suivi["clip"][str(i + 1)] = sig[1]
        planche["suivi"] = suivi
        ecrire(d / "planche.json", planche)
    change()


# ---------- versions ----------
def versions(d, type_, n):
    prefixe = "clip" if type_ == "clip" else "case"
    return sorted((d / "sortie/versions").glob(f"{prefixe}_{n:02d}__*"), reverse=True)


def fichier_actuel(d, type_, n):
    if type_ == "clip":
        f = d / f"sortie/clip_{n:02d}.mp4"
        return f if f.exists() else None
    return next((f for x in moteur.IMAGES_EXT if (f := d / f"sortie/case_{n:02d}{x}").exists()), None)


def garder_version(d, type_, n):
    """Copie l'image ou le clip actuel avant de le refaire."""
    f = fichier_actuel(d, type_, n)
    if not f:
        return
    dossier = d / "sortie/versions"
    dossier.mkdir(parents=True, exist_ok=True)
    s = f.stat()
    if any(v.stat().st_size == s.st_size and v.stat().st_mtime_ns == s.st_mtime_ns for v in versions(d, type_, n)):
        return
    date = time.strftime("%Y%m%d-%H%M%S", time.localtime(s.st_mtime))
    shutil.copy2(f, dossier / f"{f.stem}__{date}-{secrets.token_hex(2)}{f.suffix}")


def liste_versions(p, q, type_, n):
    d = dossier_planche(p, q)
    return [{"nom": v.name, "url": adresse(v), "date": v.stat().st_mtime} for v in versions(d, type_, n)]


def remettre_version(p, q, type_, n, nom):
    with VERROU:
        d = dossier_planche(p, q)
        v = next((x for x in versions(d, type_, n) if x.name == nom), None)
        if not v:
            raise Erreur("Cette version n'existe plus.", 404)
        garder_version(d, type_, n)
        ancien = fichier_actuel(d, type_, n)
        if ancien and ancien.suffix != v.suffix:
            ancien.unlink()                         # déjà copié dans versions/
        prefixe = "clip" if type_ == "clip" else "case"
        shutil.move(str(v), str(d / f"sortie/{prefixe}_{n:02d}{v.suffix}"))
        noter(d, type_, [n])


def remplacer_image(p, q, n, fichier, extension):
    """L'auteur préfère sa propre image à celle qui a été générée."""
    if extension not in moteur.IMAGES_EXT:
        raise Erreur("Utilisez une image PNG, JPG ou WebP.")
    verifier_image(fichier)
    with VERROU:
        d = dossier_planche(p, q)
        c = next((c for c in lire_scenario(d) if c["case"] == n), None)
        if not c or c.get("image_fournie"):
            raise Erreur("Cette case utilise un de vos dessins : changez-le dans l'onglet Dessins.")
        garder_version(d, "image", n)
        ancien = fichier_actuel(d, "image", n)
        if ancien:
            ancien.unlink()
        shutil.move(str(fichier), str(d / f"sortie/case_{n:02d}{extension}"))
        noter(d, "image", [n])


def archiver_production(d, ancien_scenario):
    """Après un nouveau scénario : les images, clips et film de l'ancien sont rangés à part, jamais mélangés."""
    s = d / "sortie"
    a_ranger = [f for f in s.iterdir() if f.is_file() and re.match(r"(?:case|clip|suite)_\d+\.|film\.mp4|liste\.txt", f.name)]
    encore = [f for t in ("clip", "case") for f in (s / "versions").glob(f"{t}_*")] if (s / "versions").exists() else []
    if not a_ranger and not encore:
        return
    dossier = s / "versions" / f"scenario_{time.strftime('%Y%m%d-%H%M%S')}"
    dossier.mkdir(parents=True)
    if ancien_scenario:
        ecrire(dossier / "scenario.json", ancien_scenario)
    for f in a_ranger + encore:
        shutil.move(str(f), str(dossier / f.name))


# ---------- préparation d'une production ----------
def ecrire_reglages(p, d):
    """Réglages lus par le moteur dans le dossier de la planche."""
    projet = lire_projet(p)
    ecrire(d / "reglages.json", {**REGLAGES, **projet.get("reglages", {}), "personnages": projet.get("personnages", {})})


def retenir_personnages(p, d):
    """Ajoute au projet les personnages découverts dans cette planche. Ceux qui sont déjà connus ne changent pas."""
    trouves = lire(d / "sortie/personnages.json", {})
    with VERROU:
        projet = lire_projet(p)
        connus = {n.lower(): n for n in projet["personnages"]}
        for nom, fiche in trouves.items():
            if nom.lower() in connus:           # complète une fiche venue de l'autre mode
                projet["personnages"][connus[nom.lower()]] = {**fiche, **projet["personnages"][connus[nom.lower()]]}
            else:
                projet["personnages"][nom] = fiche
        ecrire(dossier_projet(p) / "projet.json", projet)
    change()


# ---------- reprise du travail fait dans le terminal ----------
def travail_existant():
    """Ce qu'on peut reprendre dans sortie/ et plans/, à côté de bd_animee.py."""
    cases = lire(RACINE / "sortie/scenario.json", [])
    if not isinstance(cases, list) or not cases or not all(isinstance(c, dict) and "case" in c for c in cases):
        return None
    clips = sum((RACINE / f"sortie/clip_{c['case']:02d}.mp4").exists() for c in cases)
    return {"cases": len(cases), "clips": clips, "mode": "dessins" if cases[0].get("image_fournie") else "histoire"}


def reprendre_existant(nom):
    """Copie sortie/ et plans/ dans un nouveau projet. Les originaux ne bougent pas."""
    infos = travail_existant()
    if not infos:
        raise Erreur("Rien à reprendre : sortie/scenario.json est absent.")
    p = creer_projet(nom)
    with VERROU:
        q = creer_planche(p, "Planche 1", infos["mode"])
        d, source = dossier_planche(p, q), RACINE / "sortie"
        cases = lire(source / "scenario.json")
        fichiers = ["scenario.json", "film.mp4"] + [f"clip_{c['case']:02d}.mp4" for c in cases]
        if infos["mode"] == "histoire":
            fichiers += [f"case_{c['case']:02d}.png" for c in cases]
        else:
            for n in {c.get("plan_image", c["case"]) for c in cases}:
                for x in moteur.IMAGES_EXT:
                    for f in (RACINE / f"plans/plan_{n}{x}", RACINE / f"plans/plan_{n:02d}{x}"):
                        if f.exists() and not list((d / "plans").glob(f"plan_{n}.*")):
                            shutil.copy2(f, d / f"plans/plan_{n}{x}")
        for f in fichiers:
            if (source / f).exists():
                shutil.copy2(source / f, d / "sortie" / f)
        ecrire_texte(d / "recit.txt", recit_depuis(cases, infos["mode"]))
        for quoi in ("scenario", "image", "clip", "film"):
            noter(d, quoi)
    return p, q


def recit_depuis(cases, mode):
    """Récit reconstitué à partir du scénario, quand le texte d'origine n'est pas connu."""
    if mode == "histoire":
        return "\n\n".join(" ".join(f"« {x['texte']} »" if not x["narrateur"] else x["texte"] for x in repliques(c)) for c in cases)
    plans = {}
    for c in cases:
        titre = re.sub(r"\s*\(\d+/\d+\)$", "", c.get("plan", f"Plan {c['case']}"))
        plans.setdefault(c.get("plan_image", c["case"]), [titre, []])[1].extend(repliques(c))
    return "\n\n".join("\n".join([titre if moteur.PLAN.match(titre) else f"Plan {n} : {titre}"] + [
        f"{'Cartouche' if x['narrateur'] else x['qui']} : {x['texte']}" for x in dits]) for n, (titre, dits) in sorted(plans.items()))
