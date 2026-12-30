"""File de production : une seule tâche à la fois, car la carte graphique ne porte qu'un modèle.
Chaque étape lance bd_animee.py dans le dossier de la planche, comme on le ferait dans un terminal."""
import os, re, signal, subprocess, sys, threading, time
from collections import deque

import requests

import bd_animee as moteur
from . import donnees as D

ETAPES = {"scenario": "Scénario", "images": "Images", "videos": "Clips", "montage": "Film", "film_projet": "Film complet"}
SECONDES = {"scenario": 35, "images": 25, "videos": 150, "montage": 3, "film_projet": 10}    # par case, avant d'avoir mesuré
FINIS = ("fini", "echec", "annule", "interrompu")

_travaux, _suivant = [], [1]
_signal = threading.Condition(D.VERROU)
_processus = {}         # {id du travail: Popen}
_arrets = set()


# ---------- mémoire ----------
def _fichier():
    return D.PROJETS / ".production.json"


def _sauver():
    del _travaux[:-60]
    D.ecrire(_fichier(), {"suivant": _suivant[0], "travaux": [{k: v for k, v in t.items() if k != "journal"} | {"journal": list(t["journal"])[-60:]}
                                                             for t in _travaux]})
    D.change()


def _durees():
    return {**SECONDES, **D.lire(D.PROJETS / ".durees.json", {})}


def _mesurer(etape, secondes):
    """Moyenne qui suit la vitesse réelle de la machine."""
    d = _durees()
    d[etape] = round(d[etape] * 0.6 + secondes * 0.4, 1)
    D.ecrire(D.PROJETS / ".durees.json", d)


def demarrer():
    sauve = D.lire(_fichier(), {})
    _suivant[0] = sauve.get("suivant", 1)
    for t in sauve.get("travaux", []):
        t["journal"] = deque(t["journal"], maxlen=400)
        if t["etat"] not in FINIS:
            t.update(etat="interrompu", fin=time.time(), message="L'atelier a été fermé pendant cette étape. Ce qui était terminé est gardé.")
        _travaux.append(t)
    threading.Thread(target=_ouvrier, daemon=True).start()


# ---------- file ----------
def travaux():
    with D.VERROU:
        durees, r, maintenant = _durees(), [], time.time()
        for t in _travaux:
            v = {k: x for k, x in t.items() if k not in ("journal", "tache_comfy")}
            total = t["total"] or t["prevu"]
            if t["etat"] == "attente":
                v["reste"] = total * durees[t["etape"]]
            elif t["etat"] == "encours":
                ecoule = maintenant - (t["debut_case"] or t["debut"])
                v["reste"] = max(5, (total - t["fait"]) * durees[t["etape"]] - ecoule)
                # avance doucement pendant une case, sans jamais annoncer qu'elle est finie
                v["part"] = min(0.99, (t["fait"] + min(0.95, ecoule / durees[t["etape"]])) / max(1, total))
            r.append(v)
        return r


def journal(ident):
    with D.VERROU:
        t = next((t for t in _travaux if t["id"] == ident), None)
        if not t:
            raise D.Erreur("Cette tâche n'existe plus.", 404)
        return list(t["journal"])


def active(p, q=None, etapes=None):
    return any(t["projet"] == p and (q is None or t["planche"] == q) and t["etat"] not in FINIS and (not etapes or t["etape"] in etapes)
               for t in _travaux)


def _ajouter(p, q, etape, cible, groupe, prevu):
    projet = D.lire_projet(p)
    t = {"id": _suivant[0], "projet": p, "planche": q, "etape": etape, "cible": cible, "groupe": groupe, "etat": "attente",
         "nom": ETAPES[etape], "ou": D.lire(D.dossier_planche(p, q) / "planche.json")["titre"] if q else projet["nom"],
         "projet_nom": projet["nom"], "creation": time.time(), "debut": None, "debut_case": None, "fin": None,
         "fait": 0, "total": 0, "prevu": prevu, "message": "", "journal": deque(maxlen=400), "tache_comfy": None}
    _suivant[0] += 1
    _travaux.append(t)
    return t


def numeros_a_faire(d, quoi):
    """Cases dont l'image ou le clip manque ou n'est plus à jour. Un clip refait entraîne ceux qui s'enchaînent après lui."""
    planche, cases = D.lire(d / "planche.json"), D.lire_scenario(d)
    r = []
    for c, (image, clip) in zip(cases, D.etat_cases(d, planche, cases)):
        if quoi == "images":
            if image != "ok" and not c.get("image_fournie"):
                r.append(c["case"])
        elif clip != "ok" or (c.get("suite") and r and r[-1] == c["case"] - 1):
            r.append(c["case"])
    return r


def prevoir(p, q):
    """Étapes nécessaires pour finir la planche : [(étape, nombre de cases prévu)]."""
    d = D.dossier_planche(p, q)
    r, planche = D.resume_planche(p, q), D.lire(d / "planche.json")
    if not r["recit"]:
        return []
    etapes = []
    if r["scenario"] != "ok":
        a = D.analyser(D.lire_recit(d), planche["mode"], planche.get("cases_voulues", "auto"))
        nb = a.get("clips", 0)
        if not nb:
            return []
        etapes.append(("scenario", nb))
        if planche["mode"] == "histoire":
            etapes.append(("images", nb))
        return etapes + [("videos", nb), ("montage", 1)]
    images = numeros_a_faire(d, "images")
    if images:
        etapes.append(("images", len(images)))
    planche_cases = D.lire_scenario(d)
    etats = D.etat_cases(d, planche, planche_cases)
    clips = {c["case"] for c, (_, e) in zip(planche_cases, etats) if e != "ok"} | set(images)
    for c in planche_cases:             # l'enchaînement
        if c.get("suite") and c["case"] - 1 in clips:
            clips.add(c["case"])
    if clips:
        etapes.append(("videos", len(clips)))
    if clips or r["film"] != "ok":
        etapes.append(("montage", 1))
    return etapes


def obstacles(p, q, etapes):
    """Ce qui empêcherait de finir, dit avant de lancer."""
    d = D.dossier_planche(p, q)
    planche = D.lire(d / "planche.json")
    noms = [e for e, _ in etapes]
    r = []
    if planche["mode"] == "dessins" and ("videos" in noms or "scenario" in noms):
        manquants = [str(x["n"]) for x in D.etat_dessins(d, planche) if not x["url"]]
        if manquants:
            r.append(f"Il manque le dessin {'du plan' if len(manquants) == 1 else 'des plans'} {', '.join(manquants)}.")
    return r


def devis(p, q=None):
    """Ce que « Tout produire » va faire, et en combien de temps."""
    durees, r = _durees(), {"etapes": [], "secondes": 0, "obstacles": [], "planches": 0}
    total = {}
    for x in [q] if q else D.ids_planches(p):
        if active(p, x):
            continue
        etapes = prevoir(p, x)
        bloque = obstacles(p, x, etapes)
        titre = D.lire(D.dossier_planche(p, x) / "planche.json")["titre"]
        r["obstacles"] += [b if q else f"{titre} : {b}" for b in bloque]
        if bloque or not etapes:
            continue
        r["planches"] += 1
        for e, nb in etapes:
            total[e] = total.get(e, 0) + nb
    if not q and (r["planches"] or D.film_projet(p)["etat"] != "ok") and (r["planches"] or D.film_projet(p)["planches"]):
        total["film_projet"] = 1
    r["etapes"] = [{"etape": e, "nom": ETAPES[e], "nombre": total[e], "secondes": total[e] * durees[e]} for e in ETAPES if e in total]
    r["secondes"] = sum(x["secondes"] for x in r["etapes"])
    return r


def produire(p, q=None, etape="tout", cible=None):
    with _signal:
        ajoutes = []
        if q is None:                       # tout le projet
            if active(p):
                raise D.Erreur("Ce projet est déjà en production. Attendez la fin ou annulez.", 409)
            if etape == "tout":
                for x in D.ids_planches(p):
                    etapes = prevoir(p, x)
                    if etapes and not obstacles(p, x, etapes):
                        groupe = f"g{_suivant[0]}"
                        ajoutes += [_ajouter(p, x, e, None, groupe, nb) for e, nb in etapes]
            f = D.film_projet(p)
            if ajoutes or (f["planches"] and (f["etat"] != "ok" or etape == "film_projet")):
                ajoutes.append(_ajouter(p, None, "film_projet", None, f"g{_suivant[0]}", 1))
            elif etape == "film_projet":
                raise D.Erreur("Aucune planche n'a encore de film.")
        else:
            d = D.dossier_planche(p, q)
            if active(p, q):
                raise D.Erreur("Cette planche est déjà en production. Attendez la fin ou annulez.", 409)
            groupe = f"g{_suivant[0]}"
            if etape == "tout":
                etapes = prevoir(p, q)
                if b := obstacles(p, q, etapes):
                    raise D.Erreur(" ".join(b) + " Ajoutez-le dans l'onglet Dessins.")
                ajoutes = [_ajouter(p, q, e, None, groupe, nb) for e, nb in etapes]
            elif etape == "scenario":
                planche = D.lire(d / "planche.json")
                a = D.analyser(D.lire_recit(d), planche["mode"], planche.get("cases_voulues", "auto"))
                if not a.get("clips"):
                    raise D.Erreur((a.get("alertes") or ["Écrivez d'abord le récit de la planche."])[0])
                ajoutes = [_ajouter(p, q, "scenario", None, groupe, a["clips"])]
            elif etape in ("images", "videos"):
                cases = {c["case"] for c in D.lire_scenario(d)}
                if not cases:
                    raise D.Erreur("Créez d'abord le scénario.")
                if cible is not None and (not isinstance(cible, list) or not cible or not set(cible) <= cases):
                    raise D.Erreur("Cette case n'existe plus. Rechargez la page.")
                faire = sorted(cible) if cible else numeros_a_faire(d, etape)
                if etape == "videos":
                    sans = [c["case"] for c in D.lire_scenario(d) if c["case"] in faire and not D.image_de(d, D.lire(d / "planche.json"), c)]
                    if sans:
                        raise D.Erreur(f"Il manque l'image de la case {', '.join(map(str, sans))}.")
                if faire:
                    ajoutes = [_ajouter(p, q, etape, cible and sorted(cible), groupe, len(faire))]
            elif etape == "montage":
                manquants = [c["case"] for c in D.lire_scenario(d) if not (d / f"sortie/clip_{c['case']:02d}.mp4").exists()]
                if manquants or not D.lire_scenario(d):
                    raise D.Erreur(f"Il manque {len(manquants)} clip(s) avant de monter le film.")
                ajoutes = [_ajouter(p, q, "montage", None, groupe, 1)]
            else:
                raise D.Erreur("Étape inconnue.")
        if not ajoutes:
            raise D.Erreur("Tout est déjà à jour : rien à produire.")
        _sauver()
        _signal.notify_all()
        return [t["id"] for t in ajoutes]


def annuler(ident):
    """Annule une tâche et la suite de son groupe. Les cases déjà terminées sont gardées."""
    with _signal:
        t = next((t for t in _travaux if t["id"] == ident), None)
        if not t or t["etat"] in FINIS:
            raise D.Erreur("Cette tâche est déjà terminée.", 409)
        encours = t["etat"] == "encours"
        for x in _travaux:
            if x["etat"] == "attente" and (x is t or x["groupe"] == t["groupe"]):
                x.update(etat="annule", fin=time.time(), message="Annulé.")
        if encours:
            _arrets.add(ident)
            t["message"] = "Arrêt en cours…"
        _sauver()
    if encours:
        _arreter(t)


def _arreter(t):
    proc = _processus.get(t["id"])
    if proc and proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    if t.get("tache_comfy"):            # seulement la nôtre : une autre peut venir d'un terminal
        try:
            requests.post(f"{moteur.COMFY}/queue", json={"delete": [t["tache_comfy"]]}, timeout=5)
            requests.post(f"{moteur.COMFY}/interrupt", json={"prompt_id": t["tache_comfy"]}, timeout=5)
        except requests.RequestException:
            pass


def tout_arreter():
    for t in _travaux:
        if t["etat"] == "encours":
            _arrets.add(t["id"])
            _arreter(t)


def nettoyer():
    with D.VERROU:
        _travaux[:] = [t for t in _travaux if t["etat"] not in FINIS]
        _sauver()


# ---------- exécution ----------
def _ouvrier():
    while True:
        with _signal:
            t = next((t for t in _travaux if t["etat"] == "attente"), None)
            if not t:
                _signal.wait()
                continue
            t.update(etat="encours", debut=time.time())
            _sauver()
        try:
            etat, message = _executer(t)
        except D.Erreur as e:
            etat, message = "echec", str(e)
        except Exception as e:          # une panne ne doit pas arrêter la file
            etat, message = "echec", f"Problème inattendu : {type(e).__name__} : {e}"
        with _signal:
            if t["id"] in _arrets:
                _arrets.discard(t["id"])
                etat, message = "annule", "Annulé. Ce qui était terminé est gardé."
            t.update(etat=etat, message=message, fin=time.time(), tache_comfy=None)
            if etat != "fini":
                for x in _travaux:
                    if x["groupe"] == t["groupe"] and x["etat"] == "attente":
                        x.update(etat="annule", fin=time.time(), message=f"Non lancé : l'étape « {t['nom']} » ne s'est pas terminée.")
            _sauver()


def _controler_services(etape):
    if etape == "scenario" and not _repond_lm():
        raise D.Erreur("LM Studio ne répond pas. Ouvrez-le, puis Developer > Local API server, et relancez.")
    if etape in ("images", "videos"):
        try:
            requests.get(f"{moteur.COMFY}/queue", timeout=8).raise_for_status()
        except requests.RequestException:
            raise D.Erreur("ComfyUI ne répond pas. Démarrez-le, puis relancez : seules les cases manquantes seront faites.")


def _repond_lm():
    moteur._lms = None                  # LM Studio a pu changer de port ou s'arrêter
    return moteur.lmstudio(False)


def _executer(t):
    if t["etape"] == "film_projet":
        return _film_projet(t)
    p, q, etape = t["projet"], t["planche"], t["etape"]
    d = D.dossier_planche(p, q)
    _controler_services(etape)
    planche, avant = D.lire(d / "planche.json"), D.lire_scenario(d)
    D.ecrire_reglages(p, d)
    signature = None
    if etape == "scenario":
        # le récit peut être modifié pendant l'écriture : on garde celui qui a servi
        recit = D.lire_recit(d)
        signature = D.signature_recit(d, planche)
        D.ecrire_texte(d / "recit_utilise.txt", recit)
        args = ["scenario", "recit_utilise.txt", planche.get("cases_voulues", "auto")] if planche["mode"] == "histoire" \
            else ["importer", "recit_utilise.txt"]
    elif etape == "montage":
        args, t["total"] = ["montage"], 1
    else:
        numeros = t["cible"] or numeros_a_faire(d, etape)
        if not numeros:
            return "fini", "Déjà à jour."
        t["total"] = len(numeros)
        for n in numeros:
            D.garder_version(d, "clip" if etape == "videos" else "image", n)
        args = [etape, ",".join(map(str, numeros))]
    code = _lancer(t, [sys.executable, "-u", str(D.RACINE / "bd_animee.py"), *args], d,
                   lambda ligne: _suivre(t, d, avant, ligne))
    if code or t["id"] in _arrets:
        if etape == "scenario":         # le modèle resterait dans la carte graphique
            moteur.liberer_lmstudio()
        return "echec", _expliquer(t)
    if etape == "scenario":
        D.archiver_production(d, avant)
        D.noter(d, "scenario")
        with D.VERROU:
            planche = D.lire(d / "planche.json")
            planche["suivi"]["scenario"] = signature
            D.ecrire(d / "planche.json", planche)
        D.retenir_personnages(p, d)
        t["fait"] = t["total"]
        _mesurer("scenario", (time.time() - t["debut"]) / max(1, t["total"]))
        nb = len(D.lire_scenario(d))
        return "fini", f"{nb} case{'s' if nb > 1 else ''}."
    if etape == "montage":
        D.noter(d, "film")
        t["fait"] = 1
        return "fini", "Le film est prêt."
    return "fini", f"{t['fait']} {'clip' if etape == 'videos' else 'image'}{'s' if t['fait'] > 1 else ''}."


def _lancer(t, commande, dossier, suivre):
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    if moteur._lms:
        env["LMSTUDIO_URL"] = moteur._lms
    # groupe à part : arrêter une tâche arrête aussi le FFmpeg qu'elle a lancé
    proc = subprocess.Popen(commande, cwd=dossier, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", start_new_session=True)
    _processus[t["id"]] = proc
    if t["id"] in _arrets:              # annulé juste avant le lancement
        _arreter(t)
    try:
        for ligne in proc.stdout:
            ligne = ligne.rstrip()
            if ligne:
                with D.VERROU:
                    t["journal"].append(ligne)
                suivre(ligne)
        return proc.wait()
    finally:
        _processus.pop(t["id"], None)


def _suivre(t, d, cases, ligne):
    """Traduit ce que le moteur affiche en avancement."""
    if m := re.search(r"tâche ([0-9a-f-]{20,})\)", ligne):
        t["tache_comfy"] = m.group(1)
        if t["id"] in _arrets:
            _arreter(t)
    elif m := re.match(r"--- (?:Vidéo|Image), case (\d+)", ligne):
        t["debut_case"], t["message"] = time.time(), f"Case {m.group(1)}"
    elif m := re.match(r"Créé : \S*?(clip|case)_(\d+)\.", ligne):
        quoi, n = ("clip" if m.group(1) == "clip" else "image"), int(m.group(2))
        D.noter(d, quoi, [n], cases)
        t["fait"] += 1
        _mesurer(t["etape"], time.time() - (t["debut_case"] or t["debut"]))
    elif m := re.match(r"--- Case (\d+)/(\d+)", ligne):
        t.update(fait=int(m.group(1)) - 1, total=int(m.group(2)), debut_case=time.time(), message=f"Case {m.group(1)} sur {m.group(2)}")
    elif m := re.match(r"--- .*\((\d+)/(\d+)\) : \d+ clip", ligne):
        t.update(fait=int(m.group(1)) - 1, total=int(m.group(2)), debut_case=time.time(), message=f"Plan {m.group(1)} sur {m.group(2)}")
    elif ligne.startswith("--- "):
        t["message"] = ligne[4:80]
    elif ligne.startswith("On vide la mémoire"):
        t["message"] = "Mémoire insuffisante : nouvel essai"
    D.change()


def _expliquer(t):
    """La cause d'un échec, en français simple."""
    lignes = [l for l in t["journal"] if l.strip()]
    tout = "\n".join(lignes[-40:])
    if re.search(r"Mémoire de la carte graphique insuffisante", tout):
        autre = re.findall(r"un autre programme occupe (\d+) Mio.*?: (.+?) \(pid", tout)
        qui = f" {autre[-1][1].split('/')[-1].split()[0]} en occupe {f"{int(autre[-1][0]) / 1024:.1f}".replace(".", ",")} Go : fermez-le." if autre else \
            " Fermez les programmes qui l'utilisent, ou redémarrez ComfyUI."
        return "La carte graphique n'a plus assez de mémoire." + qui + " Relancez ensuite : seules les cases manquantes seront faites."
    if re.search(r"ConnectionError|ConnectionRefused|Max retries|RemoteDisconnected|Read timed out|ReadTimeout", tout):
        qui = "LM Studio" if t["etape"] == "scenario" else "ComfyUI"
        return f"{qui} a cessé de répondre. Redémarrez-le, puis relancez."
    if "Traceback" in tout:
        return f"Le moteur s'est arrêté : {lignes[-1][:300]}"
    return (lignes[-1][:400] if lignes else "Le moteur s'est arrêté sans explication.")


def _film_projet(t):
    """Assemble les films des planches, dans l'ordre du projet, ramenés à la même taille."""
    p = t["projet"]
    films = [D.dossier_planche(p, q) / "sortie/film.mp4" for q in D.ids_planches(p)]
    films = [f for f in films if f.exists()]
    if not films:
        raise D.Erreur("Aucune planche n'a encore de film.")
    marques, dossier = [D.marque(f) for f in films], D.dossier_projet(p)
    l, h = moteur.taille_video() or (1024, 576)
    entrees, filtres = [], []
    for i, f in enumerate(films):
        entrees += ["-i", str(f)]
        filtres.append(f"[{i}:v:0]scale={l}:{h}:force_original_aspect_ratio=decrease,pad={l}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=25,"
                       f"format=yuv420p[v{i}];[{i}:a:0]aresample=48000,aformat=channel_layouts=stereo[a{i}]")
    chaine = ";".join(filtres) + ";" + "".join(f"[v{i}][a{i}]" for i in range(len(films))) + f"concat=n={len(films)}:v=1:a=1[v][a]"
    provisoire = dossier / ".film_en_cours.mp4"
    t["total"], t["message"] = 1, f"{len(films)} planche{'s' if len(films) > 1 else ''}"
    code = _lancer(t, ["ffmpeg", "-v", "error", "-y", *entrees, "-filter_complex", chaine, "-map", "[v]", "-map", "[a]", "-c:v", "libx264",
                       "-crf", "18", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(provisoire)], dossier, lambda ligne: None)
    if code or t["id"] in _arrets:
        provisoire.unlink(missing_ok=True)
        return "echec", _expliquer(t)
    os.replace(provisoire, dossier / "film.mp4")
    with D.VERROU:
        projet = D.lire_projet(p)
        projet["film"] = D.empreinte(marques)
        D.ecrire(dossier / "projet.json", projet)
    t["fait"] = 1
    return "fini", "Le film complet est prêt."


# ---------- état de la machine ----------
_systeme = {"date": 0, "valeur": None}


def systeme(force=False):
    if not force and time.time() - _systeme["date"] < 8 and _systeme["valeur"]:
        return _systeme["valeur"]
    import shutil
    r = {"ffmpeg": bool(shutil.which("ffmpeg") and shutil.which("ffprobe")), "lm": False, "modele": None, "comfy": False, "carte": None}
    try:
        url = next(u for u in [os.environ.get("LMSTUDIO_URL"), "http://localhost:1234/v1", "http://localhost:1235/v1"] if u and _joint(f"{u}/models"))
        modeles = requests.get(f"{url}/models", timeout=3).json().get("data", [])
        r["lm"], r["modele"] = True, next((m["id"] for m in modeles if "embed" not in m["id"]), None)
    except (StopIteration, requests.RequestException, ValueError):
        pass
    r["comfy"] = _joint(f"{moteur.COMFY}/system_stats")
    try:
        x = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.used", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=10).stdout.splitlines()[0].rsplit(",", 2)
        r["carte"] = {"nom": x[0].strip(), "total": int(x[1]), "utilise": int(x[2])}
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        pass
    ecrit = any(t["etat"] == "encours" and t["etape"] == "scenario" for t in list(_travaux))
    r["occupants"] = [{"mio": m, "pid": pid, "nom": _nom_programme(c)} for m, pid, c in moteur.occupants_carte()
                      if not (ecrit and _est_lmstudio(c))]      # pendant le scénario, il travaille pour nous
    _systeme.update(date=time.time(), valeur=r)
    return r


def _est_lmstudio(commande):
    return bool(re.search(r"(?i)lm-?studio|llama-server|llmster", commande))


def _nom_programme(commande):
    if _est_lmstudio(commande):
        return "LM Studio"
    mots = [m.split("/")[-1] for m in commande.split() if not m.startswith("-")]
    return next((m for m in mots if not re.fullmatch(r"python[\d.]*", m)), mots[0] if mots else "programme inconnu")[:40]


def _joint(url):
    try:
        return requests.get(url, timeout=3).ok
    except requests.RequestException:
        return False
