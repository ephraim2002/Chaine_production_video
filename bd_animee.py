#!/usr/bin/env python3
"""BD animée : LM Studio -> ComfyUI (Z-Image Turbo + LTX-2.3) -> FFmpeg.

Ordre d'utilisation :
  python bd_animee.py verifier                 contrôle toute l'installation
  python bd_animee.py scenario histoire.txt 3  découpe l'histoire en 3 cases
  python bd_animee.py scenario histoire.txt auto  le modèle choisit le nombre de cases
  python bd_animee.py importer plan.docx       scénario depuis un fichier Word (vos propres images)
  python bd_animee.py images                   (ou : images 2  pour la case 2)
  python bd_animee.py videos                   (ou : videos 2)
  python bd_animee.py montage                  assemble sortie/film.mp4
"""
import base64, copy, json, os, random, re, shutil, subprocess, sys, time
from pathlib import Path

import requests

COMFY = "http://127.0.0.1:8188"
SORTIE = Path("sortie")
WF_IMAGE = Path("workflow_image.json")
WF_VIDEO = Path("workflow_video.json")

# Interrupteurs du workflow LTX-2.3 (titres tels qu'ils apparaissent dans l'export)
TITRE_T2V = "Switch to Text to Video?"                 # doit rester sur False (image vers vidéo)
TITRE_AMELIORATION = "Boolean (Enable Prompt Enhance)"  # False = on envoie notre prompt tel quel
AMELIORER_PROMPT = False

# Nombre de cases en mode « auto » (chaque case = un clip de 5 secondes)
CASES_MIN = 3
CASES_MAX = 8

# Style graphique : à adapter à votre BD (utilisé pour les images ET les vidéos)
STYLE = ("semi-realistic comic-book illustration, bold black ink outlines, "
         "fine cross-hatching, warm golden and earthy colors, painted textures")

CONSIGNE = """Tu es scénariste de bande dessinée animée. Découpe l'histoire en {N}.
Chaque case est une scène de 5 secondes. Réponds avec un objet JSON de la forme :
{"cases": [{"case": 1, "image": "...", "video": "...", "dialogue": "..."}]}

"image" (en anglais) : l'image fixe. Décor, personnages, pose, cadrage. Décris
chaque personnage de façon COMPLÈTE et IDENTIQUE dans toutes les cases (âge, visage,
cheveux, vêtements et couleurs). Termine par : "{STYLE}, no text".

"video" (en anglais, sauf les répliques) : le prompt complet pour animer cette image,
en sections séparées par une ligne vide, dans cet ordre :
Style: hand-drawn 2D animation in the exact style of the reference image, {STYLE}. Smooth, deliberate, natural animation.
Scene: décor et lumière.
Characters: mêmes descriptions physiques que dans "image".
Action: avec minutage, par exemple "from 0 to 2 seconds, ... from 2 to 4 seconds, ...", 5 secondes au total.
Camera: mouvement de caméra.
Dialogue: qui parle, description de la voix, puis la réplique entre guillemets, en français. Sans parole : "No dialogue."
Audio: ambiances sonores et musique.

"dialogue" (en français) : la réplique, pour la relecture."""


CONSIGNE_IMPORT = """Tu es réalisateur de films d'animation. Tu reçois un ou plusieurs plans d'une bande dessinée
animée, extraits d'un document Word en français. Chaque plan devient une vidéo de 5 secondes, animée à
partir d'une image déjà dessinée. Transforme chaque plan en mise en scène riche, vivante et réaliste.
Réponds avec un objet JSON {"cases": [...]}, un élément par plan, dans l'ordre du document.

FIDÉLITÉ
- Reprends TOUTES les actions et TOUTES les interdictions du document (mains fixes, objet immobile, sans sourire...).
- N'ajoute aucun personnage, objet important, événement ni réplique. Ne fusionne et n'invente aucun plan.
- Tu peux enrichir par des détails discrets et plausibles : respiration, battement de paupières, regard,
  micro-expression, tissu qui bouge. Ils ne contredisent jamais le document.
- Si l'image du plan est jointe, elle fait foi : décris seulement les personnages, objets et décors qu'on y voit.
- N'ajoute aucun geste de la main, contact ou caresse absent du document. Le bébé ou l'objet tenu ne change pas de place.
- N'invente jamais lunettes, chapeau, meuble, mur, rideau ou vêtement. Lieu non précisé et pas d'image :
  écris "Same setting as in the reference image."

RÉALISME
- Des gestes lents, petits et physiquement possibles en 5 secondes. Un seul geste principal par personnage.
- Décris ce qu'on VOIT : écris "her brows tighten and her chest rises", pas "she is in pain".
- Désigne chaque personnage par son nom ou son rôle, jamais seulement par "he" ou "she".

CHAMPS (tous en ANGLAIS, sauf "plan" et "texte")
- "plan" : l'intitulé du plan, recopié du document.
- "image" : 2 phrases décrivant l'image de départ.
- "scene" : 2 ou 3 phrases. Lieu, époque, lumière, atmosphère, éléments du décor qui bougent ou restent stables.
- "characters" : chaque personnage présent, avec son rôle, sa position, son attitude et son expression.
  Personne dans le plan : "No characters in this shot."
  N'invente ni vêtements ni couleurs absents du document : l'image les montre déjà.
- "contraintes" : tout ce que le document veut immobile, stable, absent ou interdit
  dans CE plan, et rien d'autre. Sans contrainte : "Everything else stays stable."
- "action" : 4 à 6 phrases qui respectent "contraintes" et reprennent chaque mouvement du document,
  y compris animaux, feuillage et flamme, avec ce minutage : "From 0 to 2 seconds, ... From 2 to 4 seconds, ...
  From 4 to 5 seconds, ...". Qui bouge, quelle partie du corps, comment. Aucune parole citée ici.
- "camera" : le mouvement de caméra du document, son rythme et le sujet cadré. "Rapprochement" = "Slow push-in",
  "recul" = "Slow pull-back", "caméra fixe" ou aucune indication = "Static camera."
- "audio" : tous les bruitages du document, traduits et décrits (proche, lointain, doux...). Aucune musique
  si le document n'en demande pas.
- "repliques" : une entrée par réplique, dans l'ordre ; liste vide si personne ne parle.
  - "personnage" : qui parle, en anglais (nom propre, ou rôle : "The midwife",
    "The girl in red") ; "Narrator" seulement pour un narrateur.
  - "voix" : âge, timbre et émotion de la voix, en anglais (ex. "warm, tired voice of a young woman").
  - "texte" : la réplique en FRANÇAIS, recopiée mot pour mot. Jamais de bruitages ici.

Ignore le prompt négatif et les notes de production. Ne recopie pas les consignes de style : elles sont ajoutées ensuite.

EXEMPLE du niveau de détail attendu pour "action" (autre histoire, ne pas recopier) :
"From 0 to 2 seconds, the old fisherman slowly lowers his eyes to the net on his knees, his shoulders sinking as
he breathes out. From 2 to 4 seconds, his right thumb slides along one knot while his left hand stays still, and
the edge of his sleeve trembles in the breeze. From 4 to 5 seconds, he blinks once and the corner of his mouth
lifts slightly. The boat and the horizon stay steady."
"""

STYLE_VIDEO = ("hand-drawn 2D animation in the exact style of the reference image, {STYLE}. "
               "Smooth, deliberate, natural animation. Faces, skin tones, clothing, black hatching, "
               "earthy palette, light and textures stay consistent with the reference image.")


# ---------- LM Studio ----------
_lms = None


def lmstudio(obligatoire=True):
    """Adresse du serveur LM Studio (essaie les ports 1234 puis 1235)."""
    global _lms
    if _lms:
        return _lms
    candidats = [os.environ["LMSTUDIO_URL"]] if os.environ.get("LMSTUDIO_URL") else []
    candidats += [f"http://localhost:{p}/v1" for p in (1234, 1235)]
    for url in candidats:
        try:
            requests.get(f"{url}/models", timeout=3).raise_for_status()
            _lms = url
            return url
        except requests.RequestException:
            continue
    if obligatoire:
        sys.exit("LM Studio ne répond pas (ports 1234 et 1235). "
                 "Démarrez le serveur : Developer > Local API server.")
    return None


def liberer_lmstudio():
    lms = shutil.which("lms") or str(Path.home() / ".lmstudio/bin/lms")
    if Path(lms).exists() or shutil.which("lms"):
        subprocess.run([lms, "unload", "--all"], capture_output=True)
        print("LM Studio : modèle déchargé.")
    else:
        print("Pensez à cliquer sur Eject dans LM Studio.")


# ---------- ComfyUI : outils ----------
def liberer_comfy():
    try:
        requests.post(f"{COMFY}/free", timeout=30,
                      json={"unload_models": True, "free_memory": True})
    except requests.RequestException:
        pass


def charger_workflow(chemin):
    if not chemin.exists():
        sys.exit(f"Fichier introuvable : {chemin}")
    wf = json.loads(chemin.read_text(encoding="utf-8"))
    if "nodes" in wf:
        sys.exit(f"{chemin} est au format normal. Refaites : Workflow > Export (API).")
    return wf


def noeuds(wf, titre):
    return [n for n in wf.values() if n.get("_meta", {}).get("title") == titre]


def noeud(wf, titre, obligatoire=True):
    t = noeuds(wf, titre)
    if len(t) > 1:
        sys.exit(f"{len(t)} nœuds s'appellent « {titre} » : gardez-en un seul.")
    if not t:
        if obligatoire:
            sys.exit(f"Aucun nœud nommé « {titre} » dans le workflow.")
        return None
    return t[0]["inputs"]


def trouver_prompt(wf):
    """Nœud de texte du prompt : titre PROMPT si présent, sinon détection automatique."""
    t = noeuds(wf, "PROMPT")
    if len(t) == 1:
        return t[0]["inputs"]
    if len(t) > 1:
        sys.exit(f"{len(t)} nœuds s'appellent « PROMPT » : gardez-en un seul.")
    enc = [n["inputs"] for n in wf.values() if n.get("class_type") == "CLIPTextEncode"]
    relies = [i for i in enc if isinstance(i.get("text"), list)]   # le positif reçoit un lien
    if len(relies) == 1:
        return relies[0]
    if len(enc) == 1:
        return enc[0]
    chaines = [n["inputs"] for n in wf.values()
               if n.get("class_type") == "PrimitiveStringMultiline"]
    if len(chaines) == 1:
        return chaines[0]
    sys.exit("Impossible de repérer le nœud de texte du prompt : renommez-le PROMPT.")


def trouver_image(wf):
    """Nœud Load Image : titre IMAGE si présent, sinon l'unique LoadImage."""
    t = noeuds(wf, "IMAGE")
    if len(t) == 1:
        return t[0]["inputs"]
    li = [n["inputs"] for n in wf.values() if n.get("class_type") == "LoadImage"]
    if len(li) == 1:
        return li[0]
    sys.exit("Impossible de repérer le nœud Load Image : renommez-le IMAGE.")


def valeur_bool(wf, lien):
    """Valeur (True/False) du nœud branché sur un interrupteur, ou None."""
    if isinstance(lien, list):
        n = wf.get(str(lien[0]))
        if n and isinstance(n["inputs"].get("value"), bool):
            return n["inputs"]["value"]
    return None


def remplacer_texte(wf, entrees, texte, profondeur=0):
    cles = ("text", "prompt", "value", "string")
    for cle in cles:
        if isinstance(entrees.get(cle), str):
            entrees[cle] = texte
            return True
    if profondeur >= 6:
        return False
    # aiguillage : on suit la branche réellement utilisée (sinon les deux)
    if "on_true" in entrees and "on_false" in entrees:
        v = valeur_bool(wf, entrees.get("switch"))
        branches = ["on_true"] if v is True else ["on_false"] if v is False \
            else ["on_true", "on_false"]
        ok = False
        for b in branches:
            lien = entrees.get(b)
            amont = wf.get(str(lien[0])) if isinstance(lien, list) else None
            if amont:
                print(f"     (aiguillage : branche {b}, nœud {lien[0]} : {amont.get('class_type')})")
                ok = remplacer_texte(wf, amont["inputs"], texte, profondeur + 1) or ok
        return ok
    # le texte vient d'un autre nœud (lien) : on remonte jusqu'à lui
    for cle in cles:
        lien = entrees.get(cle)
        if isinstance(lien, list):
            amont = wf.get(str(lien[0]))
            if amont:
                print(f"     (texte écrit dans le nœud {lien[0]} : {amont.get('class_type')})")
                return remplacer_texte(wf, amont["inputs"], texte, profondeur + 1)
    return False


def ecrire_texte(wf, entrees, texte):
    if not remplacer_texte(wf, entrees, texte):
        sys.exit("Impossible de trouver où écrire le texte. Contenu du nœud : "
                 + json.dumps(entrees, ensure_ascii=False)[:400])


def taille_video():
    """(largeur, hauteur) réglées dans le workflow vidéo (nœuds Width / Height)."""
    if not WF_VIDEO.exists():
        return None
    wf = json.loads(WF_VIDEO.read_text(encoding="utf-8"))
    w, h = noeud(wf, "Width", False), noeud(wf, "Height", False)
    if w and h and isinstance(w.get("value"), int) and isinstance(h.get("value"), int):
        return w["value"], h["value"]
    return None


def executer(wf, destination):
    for n in wf.values():
        for cle in ("seed", "noise_seed"):
            if isinstance(n["inputs"].get(cle), int):
                n["inputs"][cle] = random.randint(0, 2**32)
    r = requests.post(f"{COMFY}/prompt", json={"prompt": wf}, timeout=60)
    if not r.ok:
        sys.exit(f"ComfyUI refuse le workflow : {r.text}")
    ident = r.json()["prompt_id"]
    print("En cours... (suivez l'avancement dans ComfyUI)")
    while True:
        h = requests.get(f"{COMFY}/history/{ident}", timeout=60).json()
        if ident in h:
            break
        time.sleep(3)
    if h[ident].get("status", {}).get("status_str") == "error":
        sys.exit("Erreur dans ComfyUI : regardez son terminal.")
    for sorties in h[ident]["outputs"].values():
        for liste in sorties.values():
            for f in liste if isinstance(liste, list) else []:
                if isinstance(f, dict) and f.get("type") == "output":
                    data = requests.get(f"{COMFY}/view", params=f, timeout=600)
                    data.raise_for_status()
                    chemin = destination.with_suffix(Path(f["filename"]).suffix)
                    chemin.write_bytes(data.content)
                    print("Créé :", chemin)
                    return
    sys.exit("Aucun fichier produit : le workflow a-t-il un nœud Save Image / Save Video ?")


IMAGES_EXT = (".png", ".jpg", ".jpeg", ".webp")
DOSSIER_PLANS = Path("plans")


def trouver_image_case(n):
    """Image du plan n : sortie/case_01.png, plans/plan_1.jpg, plans/1.png, etc."""
    noms = [f"case_{n:02d}", f"case_{n}", f"plan_{n:02d}", f"plan_{n}",
            f"plan{n}", f"plan {n}", f"{n:02d}", f"{n}"]
    for dossier in (SORTIE, DOSSIER_PLANS):
        if not dossier.exists():
            continue
        presents = {f.name.lower(): f for f in dossier.iterdir() if f.is_file()}
        for nom in noms:
            for ext in IMAGES_EXT:
                if f"{nom}{ext}" in presents:
                    return presents[f"{nom}{ext}"]
    return None


def taille_image(chemin):
    if not shutil.which("ffprobe"):
        return None
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                        "-show_entries", "stream=width,height", "-of", "csv=p=0",
                        str(chemin)], capture_output=True, text=True)
    try:
        largeur, hauteur = r.stdout.strip().split(",")[:2]
        return int(largeur), int(hauteur)
    except ValueError:
        return None


def lire_cases():
    p = SORTIE / "scenario.json"
    if not p.exists():
        sys.exit("Lancez d'abord : python bd_animee.py scenario histoire.txt")
    return json.loads(p.read_text(encoding="utf-8"))


def choisir(cases, seulement):
    return [c for c in cases if not seulement or c["case"] == int(seulement)]


# ---------- étapes ----------
def verifier():
    ok = True

    def ligne(bon, texte):
        nonlocal ok
        ok = ok and bon
        print(("[OK] " if bon else "[!!] ") + texte)

    url = lmstudio(False)
    if url:
        m = requests.get(f"{url}/models", timeout=5).json()["data"]
        ligne(True, f"LM Studio répond sur {url} ({len(m)} modèle(s) : {', '.join(x['id'] for x in m[:3])})")
    else:
        ligne(False, "LM Studio ne répond pas (ports 1234 et 1235) : démarrez le serveur.")
    try:
        s = requests.get(f"{COMFY}/system_stats", timeout=5).json()
        g = s["devices"][0]
        ligne(True, f"ComfyUI répond ; carte : {g['name']}, VRAM {g['vram_total'] / 2**30:.1f} Go")
    except Exception:
        ligne(False, "ComfyUI ne répond pas sur " + COMFY)
    ligne(bool(shutil.which("ffmpeg")), "FFmpeg installé")
    try:
        import docx  # noqa: F401
        print("     (python-docx installé : la commande importer est disponible)")
    except ImportError:
        print("     (python-docx absent : nécessaire seulement pour importer ; pip install python-docx)")

    for chemin, sortie in ((WF_IMAGE, "SaveImage"), (WF_VIDEO, "SaveVideo")):
        if not chemin.exists():
            ligne(False, f"{chemin} absent")
            continue
        wf = json.loads(chemin.read_text(encoding="utf-8"))
        if "nodes" in wf:
            ligne(False, f"{chemin} : format normal, refaites Export (API)")
            continue
        ligne(any(v.get("class_type") == sortie for v in wf.values()),
              f"{chemin} : nœud {sortie} présent")
        try:
            test = copy.deepcopy(wf)
            ecrire_texte(test, trouver_prompt(test), "test")
            ligne(True, f"{chemin} : l'écriture du prompt fonctionne")
        except SystemExit as e:
            ligne(False, f"{chemin} : {e}")
        if chemin == WF_VIDEO:
            try:
                trouver_image(wf)
                ligne(True, f"{chemin} : nœud Load Image repéré")
            except SystemExit as e:
                ligne(False, f"{chemin} : {e}")
            for t in (TITRE_T2V, TITRE_AMELIORATION):
                print(f"     (interrupteur « {t} » : "
                      f"{'trouvé' if noeuds(wf, t) else 'absent, sans importance'})")
    t = taille_video()
    if t:
        print(f"     (taille vidéo {t[0]}x{t[1]} : les images seront générées à cette taille)")
    print("\nTout est prêt." if ok else "\nCorrigez les lignes [!!] puis relancez.")


def extraire_cases(texte):
    try:
        data = json.loads(texte)
    except ValueError:
        data = json.loads(texte[texte.index("["): texte.rindex("]") + 1])
    return data["cases"] if isinstance(data, dict) else data


def scenario(fichier=None, nb="3"):
    if not fichier:
        sys.exit("Usage : python bd_animee.py scenario histoire.txt 3")
    if str(nb).lower() == "auto":
        mini, maxi = CASES_MIN, CASES_MAX
        demande = f"{mini} à {maxi}"
        texte_nb = (f"un nombre de cases adapté à l'histoire (au minimum {mini}, au maximum "
                    f"{maxi}) : une case par moment clé, dans l'ordre logique des événements, "
                    "sans rien inventer")
    elif str(nb).isdigit() and int(nb) > 0:
        mini = maxi = int(nb)
        demande = str(mini)
        texte_nb = f"{mini} cases"
    else:
        sys.exit("Le nombre de cases doit être un entier (ex. 4) ou « auto ».")
    url = lmstudio()
    modeles = requests.get(f"{url}/models", timeout=10).json()["data"]
    modele = next(m["id"] for m in modeles if "embed" not in m["id"])
    print(f"Modèle utilisé : {modele} ; nombre de cases : {'automatique (' + demande + ')' if mini != maxi else demande}")
    schema = {"type": "object", "required": ["cases"], "properties": {"cases": {
        "type": "array", "items": {"type": "object",
            "required": ["case", "image", "video", "dialogue"],
            "properties": {"case": {"type": "integer"}, "image": {"type": "string"},
                           "video": {"type": "string"}, "dialogue": {"type": "string"}}}}}}
    corps = {
        "model": modele,
        "temperature": 0.6,
        "messages": [
            {"role": "system",
             "content": CONSIGNE.replace("{N}", texte_nb).replace("{STYLE}", STYLE)},
            {"role": "user", "content": Path(fichier).read_text(encoding="utf-8")},
        ],
    }
    cases = None
    for essai in range(3):
        if essai == 0:   # JSON garanti par LM Studio
            corps["response_format"] = {"type": "json_schema",
                "json_schema": {"name": "bd", "strict": True, "schema": schema}}
        else:            # repli : réponse libre
            corps.pop("response_format", None)
        r = requests.post(f"{url}/chat/completions", timeout=1800, json=corps)
        if not r.ok:
            print("LM Studio refuse la requête, nouvel essai :", r.text[:200])
            continue
        texte = r.json()["choices"][0]["message"]["content"]
        try:
            cases = extraire_cases(texte)
            if not (mini <= len(cases) <= maxi) and essai < 2:
                print(f"{len(cases)} cases reçues au lieu de {demande}, nouvel essai...")
                continue
            break
        except (ValueError, KeyError):
            print("Réponse illisible, nouvel essai...")
    if not cases:
        sys.exit("Le modèle n'a pas produit de JSON valide. Réessayez, ou prenez un modèle plus grand.")
    for i, c in enumerate(cases, 1):
        c["case"] = i
    if not (mini <= len(cases) <= maxi):
        print(f"Attention : {len(cases)} cases au lieu de {demande}.")
    print(f"{len(cases)} cases, soit environ {len(cases) * 5} secondes de film.")
    (SORTIE / "scenario.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Scénario écrit dans sortie/scenario.json : relisez et corrigez-le si besoin.")
    liberer_lmstudio()


def lire_docx(chemin):
    """Texte d'un fichier Word, dans l'ordre (paragraphes et tableaux)."""
    try:
        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError:
        sys.exit("Il manque python-docx : pip install python-docx")
    if not chemin.exists():
        sys.exit(f"Fichier introuvable : {chemin}")
    if chemin.suffix.lower() != ".docx":
        sys.exit("Enregistrez d'abord le document au format .docx (Fichier > Enregistrer sous).")
    d = docx.Document(str(chemin))
    lignes = []
    for el in d.element.body.iterchildren():
        if el.tag.endswith("}p"):
            t = Paragraph(el, d).text.strip()
            if t:
                lignes.append(t)
        elif el.tag.endswith("}tbl"):
            for ligne in Table(el, d).rows:
                cellules = []
                for cell in ligne.cells:
                    t = " ".join(p.text.strip() for p in cell.paragraphs if p.text.strip())
                    if t and t not in cellules:      # cellules fusionnées : une seule fois
                        cellules.append(t)
                if cellules:
                    lignes.append(" | ".join(cellules))
    texte = "\n".join(lignes)
    if not texte.strip():
        sys.exit("Le document est vide, ou ne contient que des images.")
    return texte


def decouper_plans(texte):
    """Un bloc de texte par plan (« Plan 1 », « Shot 2 »...), sinon le document entier."""
    debuts = list(re.finditer(r"(?im)^\s*(?:plan|shot)\s*n?°?\s*0*(\d+)\b", texte))
    numeros = [m.group(1) for m in debuts]
    if not debuts or len(set(numeros)) != len(numeros):
        return [texte], False
    fins = [m.start() for m in debuts[1:]] + [len(texte)]
    return [texte[m.start():f].strip() for m, f in zip(debuts, fins)], True


def repliques_document(source):
    """Répliques « Nom : texte » écrites sous un titre Dialogues / Voix off."""
    partie = re.split(r"(?im)^\s*(?:dialogues?|voix off|répliques?)\b.*$", source, maxsplit=1)
    trouvees = re.findall(r"(?m)^([^:\n]{1,40}?)\s*:\s*(.+)$", partie[1] if len(partie) > 1 else "")
    return [(nom, texte) for nom, texte in trouvees
            if not re.match(r"(?i)bruit|audio|son\b|ambiance|musique|note", nom)]


def schema_import(nb_repliques=0):
    texte = {"type": "string", "minLength": 2}
    replique = {"personnage": texte, "voix": texte, "texte": texte}
    champs = {c: {"type": "string", "minLength": 12} if c != "plan" else texte for c in ("plan", "image", "scene", "characters", "contraintes", "action", "camera", "audio")}
    champs["repliques"] = {"type": "array", "minItems": nb_repliques, "items": {
        "type": "object", "required": list(replique), "properties": replique}}
    return {"type": "object", "required": ["cases"], "properties": {"cases": {
        "type": "array", "items": {"type": "object", "required": list(champs), "properties": champs}}}}


def normaliser(texte):
    """Pour comparer deux textes sans tenir compte de la ponctuation ni des espaces."""
    return " ".join(re.findall(r"\w+", texte.lower()))


def defauts_plan(c, source):
    """Ce qui manque dans un plan produit par le modèle (liste vide si tout est bon)."""
    d = [f"« {k} » est vide" for k in ("image", "scene", "characters", "action", "camera", "audio")
         if not str(c.get(k) or "").strip()]
    action = str(c.get("action") or "")
    if len(action.split()) < 45 or len(re.findall(r"(?i)from \d", action)) < 2:
        d.append("« action » est trop courte ou sans minutage (From 0 to 2 seconds, ...)")
    for k in ("image", "scene", "characters", "contraintes", "action", "camera", "audio"):
        if len(re.findall(r"(?i)\b(?:le|la|les|de|des|une|est|dans|avec|sur|du|et|ses|sa)\b|[éèêàç]", str(c.get(k)))) >= 2:
            d.append(f"« {k} » est en français : écris-le en anglais")
    camera = str(c.get("camera") or "")
    if re.search(r"(?i)rapprochement|zoom avant", source) and not re.search(r"(?i)push|zoom.{0,6}in|closer", camera):
        d.append('« camera » doit être un rapprochement : "Slow push-in ..."')
    if re.search(r"(?i)recul de|zoom arrière", source) and not re.search(r"(?i)pull|zoom.{0,6}out|back", camera):
        d.append('« camera » doit être un recul : "Slow pull-back ..."')
    doc = normaliser(source)
    dites = normaliser(" ".join(str(r["texte"]) for r in c.get("repliques") or []))
    for nom, texte in repliques_document(source):
        if normaliser(texte) not in dites:
            d.append(f"il manque la réplique de {nom} : « {texte} »")
    for r in c.get("repliques") or []:
        if normaliser(r["texte"]) not in doc:
            d.append(f"la réplique « {r['texte']} » n'est pas recopiée mot pour mot")
    if not c.get("repliques") and re.search(r"(?i)dialogue|voix off|réplique", source):
        d.append("« repliques » est vide : recopie les répliques du document s'il y en a")
    return d


def assembler_plan(c):
    """Construit le prompt vidéo complet et le dialogue de relecture."""
    voix = []
    for r in c.get("repliques") or []:
        off = "Voice-over, off-screen narrator" if re.search(r"(?i)narrat|voice-?over|voix off", r["personnage"]) else r["personnage"]
        voix.append(f'{off} ({r["voix"].strip().rstrip(".")}) says in French: "{r["texte"].strip()}"')
    sections = [("Style", STYLE_VIDEO.replace("{STYLE}", STYLE)), ("Scene", c["scene"]),
                ("Characters", c["characters"]),
                ("Action", f'{c["action"].strip()} {c["contraintes"].strip()}'), ("Camera", c["camera"]),
                ("Dialogue", "\n".join(voix) or "No dialogue."), ("Audio", c["audio"])]
    return {"plan": c["plan"], "image": c["image"],
            "video": "\n\n".join(f"{nom}: {contenu.strip()}" for nom, contenu in sections),
            "dialogue": "\n".join(f'{r["personnage"]} : {r["texte"].strip()}'
                                  for r in c.get("repliques") or [])}


def demander_plans(url, modele, bloc, un_seul, image=None):
    """Fait rédiger un bloc par le modèle ; redemande en citant les défauts. Garde le meilleur essai."""
    demande = bloc + "\n\n(Rappel : tous les champs en anglais, sauf « plan » et « texte ».)"
    contenu = demande
    if image:
        genre = image.suffix.lower().lstrip(".").replace("jpg", "jpeg")
        donnees = base64.b64encode(image.read_bytes()).decode()
        contenu = [{"type": "text", "text": demande},
                   {"type": "image_url", "image_url": {"url": f"data:image/{genre};base64,{donnees}"}}]
    messages = [{"role": "system", "content": CONSIGNE_IMPORT}, {"role": "user", "content": contenu}]
    schema = schema_import(len(repliques_document(bloc)) if un_seul else 0)
    meilleur, moins = None, None
    for essai in range(3):
        r = requests.post(f"{url}/chat/completions", timeout=1800, json={
            "model": modele, "temperature": 0.4, "messages": messages,
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "plans", "strict": True, "schema": schema}}})
        if not r.ok:
            print("     LM Studio refuse la requête, nouvel essai :", r.text[:200])
            messages[1]["content"] = demande   # modèle sans vision : on continue sans l'image
            continue
        reponse = r.json()["choices"][0]["message"]["content"]
        try:
            cases = extraire_cases(reponse)
            if un_seul:
                cases = cases[:1]
            defauts = [d for c in cases for d in defauts_plan(c, bloc)]
            plans = [assembler_plan(c) for c in cases]
        except (ValueError, KeyError, TypeError, AttributeError):
            print("     Réponse illisible, nouvel essai...")
            continue
        if not plans:
            continue
        if moins is None or len(defauts) < len(moins):
            meilleur, moins = plans, defauts
        if not defauts:
            break
        if essai < 2:
            print("     À améliorer, nouvel essai :", " ; ".join(defauts))
            messages = messages[:2] + [
                {"role": "assistant", "content": reponse},
                {"role": "user", "content": "Corrige ces défauts et renvoie le JSON complet : "
                                            + " ; ".join(defauts)}]
    if meilleur and moins:
        print("     Attention, à relire :", " ; ".join(moins))
    return meilleur


def importer(fichier=None):
    """Scénario depuis un fichier Word : vos images sont fournies, rien n'est généré."""
    if not fichier:
        sys.exit("Usage : python bd_animee.py importer plan.docx")
    texte_doc = lire_docx(Path(fichier))
    url = lmstudio()
    modeles = requests.get(f"{url}/models", timeout=10).json()["data"]
    modele = next(m["id"] for m in modeles if "embed" not in m["id"])
    print(f"Modèle utilisé : {modele} ; document : {fichier} ({len(texte_doc)} caractères)")
    blocs, un_seul = decouper_plans(texte_doc)
    cases = []
    for i, bloc in enumerate(blocs, 1):
        print(f"--- {bloc.splitlines()[0][:70] if un_seul else 'Document entier'} ({i}/{len(blocs)})")
        image = trouver_image_case(i) if un_seul else None
        print(f"     (image montrée au modèle : {image})" if image else "     (sans image : texte seul)")
        plans = demander_plans(url, modele, bloc, un_seul, image)
        if not plans:
            sys.exit("Le modèle n'a pas produit de JSON valide. Réessayez, ou prenez un modèle plus grand.")
        if un_seul:
            plans[0]["plan"] = bloc.splitlines()[0]   # intitulé exact du document
        cases += plans
    for i, c in enumerate(cases, 1):
        c["case"] = i
        c["image_fournie"] = True
        c.setdefault("plan", f"Plan {i}")
    annonces = set(re.findall(r"(?i)\b(?:plan|shot)\s*n?°?\s*0*(\d+)", texte_doc))
    if annonces and len(annonces) != len(cases):
        print(f"Attention : le document cite {len(annonces)} plan(s), le modèle en a produit "
              f"{len(cases)}. Vérifiez sortie/scenario.json.")
    ancien = SORTIE / "scenario.json"
    if ancien.exists():
        shutil.copy(ancien, SORTIE / "scenario_sauvegarde.json")
        print("L'ancien scénario est conservé dans sortie/scenario_sauvegarde.json")
    ancien.write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n{len(cases)} plans, soit environ {len(cases) * 5} secondes de film.")
    print("Images à fournir (sortie/ ou plans/) :")
    for c in cases:
        n = c["case"]
        print(f"  {c['plan']:<12} -> sortie/case_{n:02d}.png   ou   plans/plan_{n}.png")
    print("Relisez sortie/scenario.json, ajoutez vos images, puis : python bd_animee.py videos")
    liberer_lmstudio()


def images(seulement=None):
    liberer_comfy()
    taille = taille_video()
    for c in choisir(lire_cases(), seulement):
        if c.get("image_fournie"):
            print(f"--- Case {c['case']} : image fournie par vous, rien à générer.")
            continue
        print(f"--- Image, case {c['case']}")
        wf = charger_workflow(WF_IMAGE)
        ecrire_texte(wf, trouver_prompt(wf), c["image"])
        if taille:   # même format que la vidéo, pour éviter le recadrage
            for n in wf.values():
                i = n["inputs"]
                if isinstance(i.get("width"), int) and isinstance(i.get("height"), int):
                    i["width"], i["height"] = taille
            print(f"     (taille de l'image : {taille[0]}x{taille[1]})")
        executer(wf, SORTIE / f"case_{c['case']:02d}")


def videos(seulement=None):
    liberer_comfy()
    for c in choisir(lire_cases(), seulement):
        image = trouver_image_case(c["case"])
        if not image:
            if c.get("image_fournie"):
                sys.exit(f"Image du plan {c['case']} absente : placez-la dans sortie/ "
                         f"(case_{c['case']:02d}.png) ou dans plans/ (plan_{c['case']}.png).")
            sys.exit(f"Image de la case {c['case']} absente : lancez d'abord « images ».")
        print(f"--- Vidéo, case {c['case']} (image : {image})")
        tv, ti = taille_video(), taille_image(image)
        if tv and ti and abs(ti[0] / ti[1] - tv[0] / tv[1]) > 0.02:
            print(f"     Attention : l'image fait {ti[0]}x{ti[1]} et la vidéo {tv[0]}x{tv[1]} : "
                  "l'image sera recadrée au centre.")
        with image.open("rb") as f:
            r = requests.post(f"{COMFY}/upload/image", files={"image": f},
                              data={"overwrite": "true"}, timeout=60)
        r.raise_for_status()
        wf = charger_workflow(WF_VIDEO)
        for n in noeuds(wf, TITRE_T2V):
            n["inputs"]["value"] = False
        for n in noeuds(wf, TITRE_AMELIORATION):
            n["inputs"]["value"] = AMELIORER_PROMPT
        ecrire_texte(wf, trouver_prompt(wf), c.get("video") or c["mouvement"])
        trouver_image(wf)["image"] = r.json()["name"]
        executer(wf, SORTIE / f"clip_{c['case']:02d}")


def montage():
    clips = [SORTIE / f"clip_{c['case']:02d}.mp4" for c in lire_cases()]
    manquants = [p.name for p in clips if not p.exists()]
    if manquants:
        sys.exit(f"Clips manquants : {manquants}")
    liste = SORTIE / "liste.txt"
    liste.write_text("".join(f"file '{p.name}'\n" for p in clips))
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(liste),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    str(SORTIE / "film.mp4")], check=True)
    print("Film prêt : sortie/film.mp4")


if __name__ == "__main__":
    etapes = {"verifier": verifier, "scenario": scenario, "importer": importer,
              "images": images, "videos": videos, "montage": montage}
    if len(sys.argv) < 2 or sys.argv[1] not in etapes:
        sys.exit(__doc__)
    SORTIE.mkdir(exist_ok=True)
    etapes[sys.argv[1]](*sys.argv[2:])