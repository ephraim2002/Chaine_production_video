#!/usr/bin/env python3
"""BD animée : LM Studio -> ComfyUI (Z-Image Turbo + LTX-2.3) -> FFmpeg.

Ordre d'utilisation :
  python bd_animee.py verifier                 contrôle toute l'installation
  python bd_animee.py scenario histoire.txt auto  raconte toute l'histoire (nombre de cases calculé)
  python bd_animee.py scenario histoire.txt 8  impose 8 cases (l'histoire est résumée si elle est trop longue)
  python bd_animee.py importer plan.docx       scénario depuis un fichier Word (vos propres images)
  python bd_animee.py images                   (ou : images 2  pour la case 2)
  python bd_animee.py videos                   (ou : videos 2 ; videos 12- pour reprendre du clip 12 à la fin)
  python bd_animee.py montage                  assemble sortie/film.mp4
"""
import base64, copy, json, math, os, random, re, shutil, subprocess, sys, time
from pathlib import Path

import requests

COMFY = "http://127.0.0.1:8188"
SORTIE = Path("sortie")
ICI = Path(__file__).resolve().parent
WF_IMAGE = next((p for p in (Path("workflow_image.json"), ICI / "workflow_image.json") if p.exists()), Path("workflow_image.json"))
WF_VIDEO = next((p for p in (Path("workflow_video.json"), ICI / "workflow_video.json") if p.exists()), Path("workflow_video.json"))

# Interrupteurs du workflow LTX-2.3 (titres tels qu'ils apparaissent dans l'export)
TITRE_T2V = "Switch to Text to Video?"                 # doit rester sur False (image vers vidéo)
TITRE_AMELIORATION = "Boolean (Enable Prompt Enhance)"  # False = on envoie notre prompt tel quel
AMELIORER_PROMPT = False

# Récit (commande scenario) : toute l'histoire est dite, chaque clip dure le temps de sa narration.
CASES_MAX = 60          # en mode « auto », une histoire plus longue est résumée
MOTS_CASE = 20          # mots dits dans une case, en moyenne...
MOTS_MAX = 27           # ... et au maximum
MOTS_SECONDE = 2.8      # vitesse de parole (mesurée : environ 3,3), avec un peu de marge
DUREE_MIN, DUREE_MAX = 4, 10    # secondes par clip
OCCUPATION_MAX = 500    # Mio de carte graphique pris par un autre programme avant de vous prévenir
RESSEMBLANCE_MIN = 0.3  # plan en plusieurs clips : en dessous, on repart de votre image
VOIX_NARRATEUR = "deep, warm, lively voice of a West African storyteller, a man in his sixties"

# Style de vos propres images (commande importer)
STYLE = ("semi-realistic comic-book illustration, bold black ink outlines, "
         "fine cross-hatching, warm golden and earthy colors, painted textures")

# Style des images générées depuis une histoire (commande scenario). Ajouté par le code à chaque
# image et à chaque vidéo : le modèle local ne peut donc pas l'oublier.
STYLE_HISTOIRE = ("2D hand-drawn anime comic illustration, clean thin dark outlines, flat cel shading with "
                  "simple two-tone shadows, large expressive eyes, simplified faces, soft painted "
                  "background, clear turquoise sky, fresh natural colors")
TEINT = "Black West African, dark brown skin, black hair"

# Réglages d'un projet de l'atelier (interface.py) : ils remplacent ceux du dessus. Absent en ligne de commande.
REGLAGES = json.loads(Path("reglages.json").read_text(encoding="utf-8")) if Path("reglages.json").exists() else {}
STYLE = REGLAGES.get("style_dessins") or STYLE
STYLE_HISTOIRE = REGLAGES.get("style_histoire") or STYLE_HISTOIRE
TEINT = REGLAGES.get("teint") or TEINT
VOIX_NARRATEUR = REGLAGES.get("voix_narrateur") or VOIX_NARRATEUR

CONSIGNE_FICHES = """Tu es directeur artistique d'une bande dessinée animée qui se passe en Afrique de l'Ouest.
Lis l'histoire et prépare les fiches qui garderont personnages et lieux identiques dans toutes les cases.

"personnages" : chaque personnage HUMAIN qui agit ou parle, narrateur compris s'il apparaît dans l'histoire.
Ni animaux, ni objets, ni groupes.
- "nom" : son nom court (1 à 3 mots), sans métier ni lien de parenté : "Moussa", pas "Moussa l'étudiant".
  Un seul nom par personne : le narrateur qui dit "moi" et le personnage qu'il se révèle être sont la même fiche.
- "genre" : woman, man, girl ou boy, d'après l'histoire.
- "physique" (en ANGLAIS) : âge, corpulence, forme du visage, coiffure ou barbe. Déduis-les de l'histoire.
  Des visages, coiffures et silhouettes bien DIFFÉRENTS d'une personne à l'autre. Aucun vêtement ici.
- "vetement" : la tenue de la liste qui convient à son sexe, son âge et son métier. Varie les tenues.
- "couleur" : la couleur de cette tenue, DIFFÉRENTE pour chaque personnage.
- "accessoire" (en ANGLAIS) : un petit objet porté sur soi, différent pour chacun, ou "no accessory". S'il est dit dans l'histoire (chapeau...), donne-le à ce
  personnage et à lui seul.
- "voix" (en ANGLAIS) : âge, timbre et façon de parler.

"narrateur" : le nom de la fiche du personnage qui raconte en disant « je » ou « moi », ou "" si le narrateur est extérieur.

"lieux" : 1 à 4 lieux RÉELLEMENT différents. Une même cour vue à plusieurs moments est UN seul lieu.
- "nom" : nom court.
- "description" (en ANGLAIS, 25 à 40 mots) : architecture ouest-africaine de l'époque, matériaux, couleurs,
  sol, végétation, objets toujours présents. Ni personnages, ni action, ni intrigue.

EXEMPLE (autre histoire, ne pas recopier) : physique "a slim man in his sixties, long narrow face, short black beard,
close-cropped hair", accessoire "a coil of rope on his shoulder"
"""

CONSIGNE_RECIT = """Tu es conteur. Tu racontes une histoire en voix off, case après case. On te donne le récit DÉJÀ DIT et
l'EXTRAIT suivant. Écris la suite du récit, en FRANÇAIS.
- "recit" : 1 à 3 phrases courtes et complètes, {MOTS} mots au total. Raconte ce qui se passe dans l'extrait : qui, où, quoi, pourquoi.
  Enchaîne avec le récit déjà dit, sans le répéter : quelqu'un qui n'a que ta voix doit tout comprendre.
  Uniquement des faits de l'extrait. Style simple, vivant, au présent. Aucun guillemet.
  L'extrait peut contenir des consignes (« Présenter... », « Montrer... », « Éviter... ») : raconte les faits, ne parle jamais
  de l'extrait, de l'épisode, de la saison, du spectateur ni du document.
- "replique" : la parole de personnage la plus importante de l'extrait, choisie dans la liste, ou "" s'il n'y en a pas d'utile.
"""

CONSIGNE_CASE = """Tu es réalisateur de bande dessinée animée. Tu mets en scène UNE case : une image fixe, puis
{D} secondes d'animation qui partent de cette image. Rends-la vivante, expressive et fidèle au PASSAGE.
Tous les champs sont en ANGLAIS.
Pendant l'animation, une voix dit le PASSAGE mot pour mot : on doit VOIR ce que la voix raconte.
Comprends l'humour et les images avant de dessiner : « l'argent s'est envolé » veut dire qu'il a disparu, volé.
Sers-toi de JUSTE AVANT et JUSTE APRÈS pour comprendre, mais ne dessine que le PASSAGE.

- "indices" : les détails concrets et visibles du PASSAGE, surtout les drôles : objet tenu, tache, objet vide ou
  plein, nombre exact, animal, geste. Rien qui vienne de JUSTE AVANT. Uniquement ce qui est écrit, rien d'inventé.
- "moment" : 1 ou 2 phrases. L'instant précis dessiné : qui fait quoi, avec quel objet. Choisis l'instant le plus
  parlant du passage, et un seul. Dessine ce que dit le PASSAGE,
  pas ce qui a été montré JUSTE AVANT : autre geste, autre cadrage.
- "lieu" : un des lieux des fiches.
- "personnages" : ceux qu'on VOIT à cet instant dans le PASSAGE, 5 au plus. N'ajoute personne d'autre. N'oublie personne qui agit dans "moment" ou "action".
  - "nom" : nom exact de la fiche.
  - "pose" : place dans l'image, position du corps, mains, objet tenu.
  - "expression" : regard, sourcils, bouche, assez marqués pour être lus dans une BD.
  Ne redécris ni vêtements ni physique : les fiches sont ajoutées ensuite.
- "cadrage" : le plan qui sert le mieux l'émotion : large pour un groupe ou une course, serré pour une réaction.
- "details" : objets et arrière-plan utiles à l'histoire, avec leur nombre et leur état exacts
  (ex. marmite vide ou pleine). Reprends les "indices". Reste logique avec "moment" :
  n'écris jamais "no meat" ou "without shoes" (le générateur d'images dessinerait l'objet), décris ce qu'on voit à la
  place : si la viande a disparu, "only smooth plain red sauce in the pot". Marmite se dit "cooking pot". Rien de moderne, pas de météo inventée.
- "action" : 4 à 6 phrases avec ce minutage : {MINUTAGE}.
  Suis l'ordre du PASSAGE. Gestes simples et possibles en {D} secondes, plus un détail vivant (tissu, vapeur, poussière,
  animal). Aucune parole citée ici. L'action continue l'image et ne change pas de lieu. Désigne chacun par son nom.
- "contraintes" : ce qui reste immobile ou identique.
- "camera" : un seul mouvement simple, ou "Static camera."
- "audio" : bruits et ambiance de la scène.
- "locuteurs" : pour chaque PAROLE numérotée, dans l'ordre, le personnage qui la dit dans l'histoire.
"""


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
- "plan" : l'intitulé du plan, recopié du document. Un "Cartouche" est une réplique du narrateur.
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

CONSIGNE_PLAN = """Tu es réalisateur de films d'animation. Une image de bande dessinée, déjà dessinée, va être animée pendant
{D} secondes. Décris cette animation, riche, vivante et réaliste. Tous les champs sont en ANGLAIS.

LIRE LE PLAN (en français)
- "On voit" : ce que montre l'image. "Prompt positif" : les gestes à animer. Reprends tout.
- "Cartouche" : le texte du narrateur. Il est dit en voix off, par quelqu'un qu'on ne voit pas. Il sert à comprendre le
  moment, l'émotion et la coutume : ne le montre jamais comme du texte dans l'image.
- "Nom : ..." : une parole dite par ce personnage.
- PASSAGE DIT PENDANT L'ANIMATION : ce qu'on entend. Les gestes et les regards doivent l'accompagner, dans le même ordre.
  Celui qui parle s'anime et les autres l'écoutent.

FIDÉLITÉ
- L'image jointe fait foi : c'est le tout début de l'animation. Décris uniquement les personnages, objets et décors qu'on y voit.
  Si le texte raconte une action déjà faite dans l'image (elle s'est accroupie, ils sont assis), n'anime pas l'action :
  continue à partir de là.
- N'ajoute aucun personnage, objet, vêtement ni événement. Personne n'entre, ne sort, ne se lève ou ne change de place
  si le plan ne le dit pas. Ce qui est tenu (bébé, calebasse) reste dans les mêmes mains.
- Respecte toutes les interdictions du plan (mains fixes, sans sourire...).

RÉALISME
- Des gestes lents, petits et possibles en {D} secondes : regard, hochement de tête, respiration, main, sourire, tissu.
- Décris ce qu'on VOIT : "her brows tighten and her chest rises", pas "she is in pain".
- Désigne chacun par son nom ou son rôle, jamais seulement par "he" ou "she".

CHAMPS
- "image" : 2 phrases décrivant l'image de départ.
- "scene" : 2 ou 3 phrases. Lieu, époque, lumière, atmosphère, éléments du décor qui bougent ou restent stables.
- "characters" : chaque personnage visible, avec son rôle, sa place dans l'image, son attitude et son expression.
  Personne : "No characters in this shot."
- "action" : 4 à 6 phrases avec ce minutage : {MINUTAGE}. Qui bouge, quelle partie du corps, comment,
  plus un détail vivant du décor (feuillage, poule, poussière, fumée) s'il est dans l'image. Aucune parole citée ici.
- "contraintes" : ce qui reste immobile ou stable.
- "camera" : le mouvement demandé par le plan. "Rapprochement" = "Slow push-in", "recul" = "Slow pull-back",
  sinon "Static camera."
- "audio" : bruitages demandés, sinon ambiance discrète du lieu montré. Pas de musique si le plan n'en demande pas.
"""

CONSIGNE_REPERES = """On te montre une image de bande dessinée et sa description en français. On te demande où est UN personnage.
"repere" : comment le reconnaître dans l'image, en ANGLAIS, en 6 à 15 mots : genre et âge, vêtement et couleur, place dans
l'image, posture. Regarde bien l'image et sers-toi de la description. N'écris aucun nom propre.
Exemple : "the young man in the beige shirt, sitting on the left".
"""

CONSIGNE_VOIX = """Voici un scénario de bande dessinée et la liste de ceux qui parlent. Pour chacun, dans l'ordre de la liste, donne une
fiche de voix en ANGLAIS, gardée dans tout le film :
- "anglais" : le nom propre tel quel ("Joseph"), ou le rôle traduit ("The matron", "The elder").
- "genre" : woman, man, girl ou boy, d'après le scénario.
- "voix" : sexe, âge, timbre et façon de parler, d'après le scénario, bien différents d'une personne à l'autre
  (ex. "calm, deep voice of a man in his thirties", "high, bright voice of a little girl").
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


def reprendre_personnages(personnages):
    """Garde l'apparence et la voix des personnages déjà connus du projet, puis note ceux de cette planche.
    personnages : {nom: fiche} ; les fiches sont complétées sur place."""
    connus = {n.lower(): f for n, f in REGLAGES.get("personnages", {}).items()}
    for nom, fiche in personnages.items():
        fiche.update({k: v for k, v in connus.get(nom.lower(), {}).items() if v})
    if REGLAGES:
        (SORTIE / "personnages.json").write_text(json.dumps(
            {n: {k: f[k] for k in ("genre", "anglais", "apparence", "voix") if f.get(k)} for n, f in personnages.items()},
            ensure_ascii=False, indent=2), encoding="utf-8")


# ---------- ComfyUI : outils ----------
def liberer_comfy():
    try:
        requests.post(f"{COMFY}/free", timeout=30,
                      json={"unload_models": True, "free_memory": True})
        time.sleep(3)   # ComfyUI rend la mémoire de la carte avec un léger retard
    except requests.RequestException:
        pass


def occupants_carte():
    """Programmes, autres que ComfyUI, qui occupent la mémoire de la carte graphique : [(Mio, pid, commande)]."""
    try:
        r = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    trouves = []
    for ligne in r.splitlines():
        try:
            pid, mo = (int(x) for x in ligne.split(","))
            commande = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
        except (ValueError, OSError):
            continue
        if mo >= OCCUPATION_MAX and "main.py" not in commande and "ComfyUI" not in commande:
            trouves.append((mo, pid, commande))
    return sorted(trouves, reverse=True)


def signaler_occupants():
    for mo, pid, commande in occupants_carte():
        print(f"     Attention : un autre programme occupe {mo} Mio de la carte graphique, fermez-le : "
              f"{commande[:80]} (pid {pid})")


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


def erreur_comfy(statut):
    for nom, detail in statut.get("messages", []):
        if nom == "execution_error":
            return str(detail.get("exception_message", "")).strip()
    return ""


def executer(wf, destination, essais=2):
    for n in wf.values():
        for cle in ("seed", "noise_seed"):
            if isinstance(n["inputs"].get(cle), int):
                n["inputs"][cle] = random.randint(0, 2**32)
    r = requests.post(f"{COMFY}/prompt", json={"prompt": wf}, timeout=60)
    if not r.ok:
        sys.exit(f"ComfyUI refuse le workflow : {r.text}")
    ident = r.json()["prompt_id"]
    print(f"En cours... (suivez l'avancement dans ComfyUI, tâche {ident})")
    while True:
        h = requests.get(f"{COMFY}/history/{ident}", timeout=60).json()
        if ident in h:
            break
        time.sleep(3)
    if h[ident].get("status", {}).get("status_str") == "error":
        erreur = erreur_comfy(h[ident]["status"])
        if not re.search(r"(?i)vram|out of memory|oom|allocation", erreur):
            sys.exit(f"Erreur dans ComfyUI : {erreur or 'regardez son terminal.'}")
        print(f"Mémoire de la carte graphique insuffisante ({erreur}).")
        signaler_occupants()
        if essais <= 1:
            sys.exit("Fermez les programmes qui utilisent la carte graphique (lecteur vidéo, LM Studio, jeux), puis "
                     "reprenez à ce clip, par exemple : python bd_animee.py videos 12-")
        print("On vide la mémoire de ComfyUI et on réessaie.")
        liberer_comfy()
        return executer(wf, destination, essais - 1)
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


def trouver_image_case(n, fournie):
    """Image du plan n. Fournie par vous (import Word) : plans/plan_1.jpg, plans/1.png, etc.
    Générée : sortie/case_01.png. Jamais l'un à la place de l'autre, pour ne pas
    reprendre une image restée d'un ancien scénario."""
    noms = [f"case_{n:02d}", f"case_{n}", f"plan_{n:02d}", f"plan_{n}",
            f"plan{n}", f"plan {n}", f"{n:02d}", f"{n}"]
    dossier = DOSSIER_PLANS if fournie else SORTIE
    if not dossier.exists():
        return None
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
    """« 12 » : ce clip seulement ; « 12- » : de 12 à la fin ; « 12-14 » : de 12 à 14 ; « 2,5,9- » : plusieurs."""
    if not seulement:
        return cases
    gardes = []
    for bout in str(seulement).split(","):
        m = re.fullmatch(r"(\d+)(-(\d*))?", bout.strip())
        if not m:
            sys.exit(f"Numéro incompris : {seulement}. Exemples : 12, 12- (jusqu'à la fin), 12-14, 2,5,9.")
        debut = int(m.group(1))
        gardes.append((debut, int(m.group(3)) if m.group(3) else (float("inf") if m.group(2) else debut)))
    return [c for c in cases if any(a <= c["case"] <= b for a, b in gardes)]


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


COULEURS = ["yellow", "red", "green", "blue", "orange", "purple", "white", "pink", "brown", "turquoise"]
TENUES_FEMME = ["printed wax-fabric wrap dress and matching headscarf", "printed blouse and long wrap skirt",
                "sleeveless summer dress", "long embroidered boubou dress"]
TENUES_HOMME = ["short-sleeved cotton shirt and plain trousers", "long-sleeved shirt and plain trousers", "long embroidered boubou robe",
                "simple cotton tunic and trousers", "sleeveless undershirt and rolled-up trousers"]
TENUES_ENFANT = ["short-sleeved buttoned cotton shirt and knee-length shorts", "school uniform shirt and shorts",
                 "crew-neck cotton shirt and long trousers"]
TENUES = TENUES_FEMME + TENUES_HOMME + TENUES_ENFANT
CADRAGES = ["Wide shot at eye level", "Wide shot from a high angle", "Full shot at eye level",
            "Medium shot at eye level", "Medium shot from a low angle", "Medium close-up showing the face and the hands"]


def en_francais(texte, noms=()):
    for n in noms:      # « Le propriétaire » n'est pas une phrase en français
        texte = re.sub(re.escape(n), "", str(texte), flags=re.I)
    return len(re.findall(r"(?i)\b(?:le|la|les|de|des|une|est|dans|avec|sur|du|et|ses|sa)\b|[éèêàç]",
                          str(texte))) >= 2


def objet(**champs):
    return {"type": "object", "required": list(champs), "properties": champs}


def liste(element, mini, maxi):
    return {"type": "array", "minItems": mini, "maxItems": maxi, "items": element}


def demander_json(url, modele, consigne, demande, schema, controle, image=None):
    """Interroge le modèle ; redemande en citant les défauts trouvés par controle. Garde le meilleur essai."""
    contenu = [{"type": "text", "text": demande}, {"type": "image_url", "image_url": {"url": image}}] if image else demande
    base = [{"role": "system", "content": consigne}, {"role": "user", "content": contenu}]
    messages, meilleur, moins = base, None, None
    for essai in range(3):
        r = requests.post(f"{url}/chat/completions", timeout=1800, json={
            "model": modele, "temperature": 0.4 + 0.25 * essai, "messages": messages, "max_tokens": 3000,
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "bd", "strict": True, "schema": schema}}})
        if not r.ok:
            print("     LM Studio refuse la requête, nouvel essai :", r.text[:200])
            base[1]["content"] = demande    # modèle sans vision : on continue sans l'image
            continue
        reponse = r.json()["choices"][0]["message"]["content"]
        try:
            data = json.loads(reponse)
            defauts = controle(data)
        except (ValueError, KeyError, TypeError, AttributeError):
            print("     Réponse illisible, nouvel essai...")
            continue
        if moins is None or len(defauts) < len(moins):
            meilleur, moins = data, defauts
        if not defauts:
            break
        if essai < 2:
            print("     À améliorer, nouvel essai :", " ; ".join(defauts))
            messages = base + [{"role": "assistant", "content": reponse},
                               {"role": "user", "content": "Corrige ces défauts et renvoie le JSON complet : "
                                                           + " ; ".join(defauts)}]
    if meilleur is None:
        sys.exit("Le modèle n'a pas produit de JSON valide. Réessayez, ou prenez un modèle plus grand.")
    if moins:
        print("     Attention, à relire :", " ; ".join(moins))
    return meilleur


def preparer_fiches(url, modele, histoire):
    """Fiches fixes des personnages et des lieux, réutilisées dans toutes les cases."""
    court, long = {"type": "string", "minLength": 2}, {"type": "string", "minLength": 40}
    schema = objet(personnages=liste(objet(nom=court, genre={"type": "string", "enum": ["woman", "man", "girl", "boy"]}, physique=long, vetement={"type": "string", "enum": TENUES},
                                           couleur={"type": "string", "enum": COULEURS},
                                           accessoire=court, voix=court), 1, 8),
                   narrateur={"type": "string"}, lieux=liste(objet(nom=court, description=long), 1, 4))

    def nomme(p):
        mot = max(re.findall(r"[^\W_]+", p["nom"]) or [""], key=len)
        return re.search(rf"(?i)\b{re.escape(mot)}\b", histoire)

    # « Moi, Tonton Affairage, ... » : le narrateur se présente
    moi = re.search(r"\b[Mm]oi, ((?:[A-ZÉÈ][\w-]+ ?){1,3}),", histoire)
    moi = moi.group(1).strip() if moi else ""

    def controle(f):
        d = []
        if moi and not any(p["nom"].lower().startswith(moi.lower()) for p in f["personnages"]):
            d.append(f"il manque la fiche de {moi}, qui raconte l'histoire")
        for p in f["personnages"]:
            if en_francais(" ".join((p["physique"], p["accessoire"], p["voix"]))):
                d.append(f"la fiche de {p['nom']} est en français : écris-la en anglais")
        noms = [p["nom"].lower() for p in f["personnages"]]
        if len(set(noms)) != len(noms):
            d.append("un personnage est en double")
        noms = [p["nom"] for p in f["personnages"]]
        for x in re.findall(r"([^.!?…:«»“”\"]+):\s*[«“\"]", histoire):     # « Le propriétaire crie : »
            if not noms_cites(x, noms) and not re.search(r"(?i)\b(?:il|elle|ils|elles|je|on|tous)\b", x):
                d.append(f"il manque la fiche de celui qui parle ici : « {' '.join(x.split())} »")
        for p in f["personnages"]:      # un nom inventé cache souvent quelqu'un qui a déjà sa fiche
            if not nomme(p):
                d.append(f"{p['nom']} n'est pas nommé dans l'histoire : supprime cette fiche, ou donne son accessoire "
                         "au personnage qu'il se révèle être")
        d += [f"la description du lieu {l['nom']} est en français : écris-la en anglais"
              for l in f["lieux"] if en_francais(l["description"])]
        return d
    fiches = demander_json(url, modele, CONSIGNE_FICHES, histoire, schema, controle)
    fiches["histoire"] = histoire
    fiches["personnages"] = [p for p in fiches["personnages"] if nomme(p)] or fiches["personnages"]
    prises, tenues, vus = set(), set(), {}
    for p in fiches["personnages"]:
        # « Moussa l'étudiant », « Bernard le mari de... » : le prénom suffit
        p["nom"] = re.sub(r"(?<=\w)\s+(?:de (?=l['’]|la )|du |des |l['’]|le |la |avec ).*$", "", p["nom"].split(",")[0].strip())
        choix = {"woman": TENUES_FEMME, "man": TENUES_HOMME}.get(p["genre"], TENUES_ENFANT)
        if p["vetement"] in tenues or p["vetement"] not in choix:
            p["vetement"] = next((t for t in choix if t not in tenues), choix[0])
        tenues.add(p["vetement"])
        if p["couleur"] in prises:      # une couleur par personnage, pour le reconnaître
            p["couleur"] = next(c for c in COULEURS if c not in prises)
        prises.add(p["couleur"])
        physique = re.sub(r"(?i)\b(?:salt-and-pepper|blond\w*|white|gr[ae]y\w*|silver\w*|red|brown)(?= (?:\w+ )?(?:hair|beard))",
                          "black", p["physique"].strip().rstrip("."))
        physique = re.sub(r"(?i),?\s*(?:and |with )?(?:\w+ )?(?:(?:fair|pale|light|white|olive|tan\w*)[\w -]*? (?:skin\w*|complexion)"
                          r"|(?:rosy|pink) cheeks)", "", physique)     # le teint est fixé par TEINT
        if p["genre"] in ("woman", "girl"):
            physique = re.sub(r"(?i),?\s*(?:with )?(?:\w+ ){0,3}(?:mustache|beard|facial hair)(?: and (?:mustache|beard))?", "", physique)
        # la tenue vient de la liste : une deuxième, glissée dans le physique, la contredirait
        physique = re.sub(r"(?i),?\s*(?:and )?(?:wearing|dressed in|clad in)\b.*$", "", physique) or physique
        if not re.search(r"(?i)\b(?:wo)?man\b|\bgirl\b|\bboy\b", physique):
            physique = f"{p['genre']}, {physique}"
        p["apparence"] = f"{physique}, wearing {p['couleur']} {p['vetement']}"
        if not p["accessoire"].lower().startswith("no"):
            p["apparence"] += f", with {p['accessoire'].strip().rstrip('.')}"
        vus.setdefault(p["nom"].lower(), p)
    fiches["personnages"] = list(vus.values())
    if moi:
        fiches["narrateur"] = next((n["nom"] for n in fiches["personnages"] if n["nom"].lower() == moi.lower()), "")
    for l in fiches["lieux"]:           # « same courtyard as above » ne veut rien dire pour l'image
        if re.search(r"(?i)\bsame\b|as (?:described )?(?:above|before)", l["description"]):
            l["description"] = fiches["lieux"][0]["description"]
    return fiches


def sans_notes(histoire):
    """Retire du document ce qui n'est pas le récit (notes, consignes au dessinateur, listes) et l'affiche."""
    garde, ecarte = [], []
    episodes = len(re.findall(r"(?im)^\s*[ée]pisode\s*\d+", histoire)) > 1
    for para in re.split(r"\n\s*\n", histoire):
        lignes = [l.strip() for l in para.splitlines() if re.search(r"\w", l)]
        if not lignes:
            continue
        note = re.match(r"(?i)(?:notes?|consignes?|sources?|remarques?)\b[^.!?]*$", lignes[0]) and len(lignes) > 1
        puces = sum(l[0] in "-•*" for l in lignes) >= 2
        resume = episodes and re.match(r"(?i)résumé\b", lignes[0])     # les épisodes racontent déjà tout
        if note or puces or resume:
            ecarte.append(" ".join(lignes))
            continue
        lignes = [l for l in lignes if not re.match(r"(?i)(?:résumé|fin de (?:la )?(?:saison|partie))\s*:?$", l)]
        texte = "\n".join(lignes)
        for ph in re.findall(r"[^.!?…«»\n]+(?:\.(?=\w)[^.!?…«»\n]+)*[.!?…]+", texte):
            if re.match(r"\s*(?:Introduire|Présenter|Montrer|Éviter|Décrire|Insister|Illustrer|Ne pas \w+(?:er|ir|re)|Pour écrire)\b", ph) \
                    or re.search(r"(?i)\b(?:l['’]extrait fourni|le spectateur|bd_animee)\b", ph):
                ecarte.append(ph.strip())
                texte = texte.replace(ph, " ")
        garde.append(texte)
    for x in ecarte:
        print("     Note de travail, non racontée :", x[:90])
    return "\n\n".join(garde)


def proches(a, b):
    """Part des mots importants de a déjà présents dans b (0 à 1)."""
    a, b = (set(re.findall(r"\w{4,}", x.lower())) for x in (a, b))
    return len(a & b) / len(a) if a else 0


def lire_recit(histoire):
    """Tout ce qui sera dit, dans l'ordre : [{texte, cite, scene, para}]. Les titres ne sont pas dits."""
    phrases, scene, titre = [], 0, ""
    for k, para in enumerate(re.split(r"\n\s*\n", histoire)):
        lignes = []
        for l in filter(None, (l.strip() for l in para.splitlines())):
            if re.match(r"(?i)(?:sc[èe]ne|case|planche|chapitre|[ée]pisode|saison|partie)\s*n?°?\s*\d+\b", l):
                scene, titre = scene + 1, l
            elif re.search(r"\w", l):
                lignes.append(l)
        texte = " ".join(lignes)
        # un titre : une ligne seule, sans ponctuation finale
        if not texte or (len(lignes) <= 2 and len(texte.split()) <= 12 and not re.search(r"[.!?…:»”\"]", texte)):
            continue
        for i, bout in enumerate(re.split(r"[«»“”\"]", texte)):
            for ph in re.findall(r"[^.!?…]+[.!?…]*", bout):
                for m in couper_phrase(ph.strip()):
                    if re.search(r"\w", m):
                        phrases.append({"texte": m, "cite": i % 2 == 1, "scene": scene, "titre": titre, "para": k})
    return phrases


def couper_phrase(ph):
    """Coupe une phrase trop longue pour un clip, à la ponctuation la plus proche du milieu."""
    mots = ph.split()
    if len(mots) <= MOTS_MAX:
        return [ph]
    milieu = len(mots) // 2
    places = [i for i in range(1, len(mots)) if mots[i - 1][-1] in ",;:)"] or [milieu]
    i = min(places, key=lambda x: abs(x - milieu))
    return couper_phrase(" ".join(mots[:i])) + couper_phrase(" ".join(mots[i:]))


def grouper(phrases, nb=None, maxi=None):
    """Répartit TOUTES les phrases, dans l'ordre, en cases équilibrées qui ne mélangent pas deux scènes.
    nb : nombre exact voulu. Renvoie None si c'est impossible sans dépasser la durée d'un clip."""
    n = len(phrases)
    mots = [len(p["texte"].split()) for p in phrases]
    cible = sum(mots) / nb if nb else MOTS_CASE
    limite = nb or min(maxi, n)
    infini = float("inf")
    cout = [[infini] * (n + 1) for _ in range(limite + 1)]
    vient = [[0] * (n + 1) for _ in range(limite + 1)]
    cout[0][0] = 0
    for k in range(1, limite + 1):
        for j in range(1, n + 1):
            total = 0
            for i in range(j - 1, -1, -1):
                total += mots[i]
                if total > MOTS_MAX or phrases[i]["scene"] != phrases[j - 1]["scene"]:
                    break
                c = cout[k - 1][i] + (total - cible) ** 2
                if j < n and phrases[j]["para"] == phrases[j - 1]["para"]:
                    c += 20                     # mieux vaut couper entre deux paragraphes
                    if phrases[j - 1]["texte"].endswith(":"):
                        c += 200                # « Elle dit : » reste avec la parole
                if c < cout[k][j]:
                    cout[k][j], vient[k][j] = c, i
    k = nb or min(range(1, limite + 1), key=lambda x: cout[x][n])
    if cout[k][n] == infini:
        return None
    groupes, j = [], n
    while k:
        groupes.insert(0, phrases[vient[k][j]:j])
        j, k = vient[k][j], k - 1
    return groupes


def resumer(url, modele, histoire, nb):
    """Histoire trop longue pour nb cases : le modèle la raconte en nb morceaux qui s'enchaînent."""
    phrases = [" ".join(ph.split()) for para in re.split(r"\n\s*\n", histoire)
               for ph in re.findall(r"[^.!?…]+[.!?…]+[ »”\"]*", " ".join(
                   l for l in para.splitlines() if re.search(r"[.!?…:»”\"]\s*$", l))) if re.search(r"\w", ph)]
    if not phrases:
        sys.exit("Aucune phrase à raconter dans ce fichier.")
    nb = min(nb, len(phrases))
    total, fait, extraits = sum(len(ph.split()) for ph in phrases), 0, [[] for _ in range(nb)]
    for ph in phrases:
        extraits[min(nb - 1, fait * nb // total)].append(ph)
        fait += len(ph.split())
    extraits = [" ".join(e) for e in extraits if e]
    groupes, dit = [], []
    for i, extrait in enumerate(extraits, 1):
        print(f"--- Récit {i}/{len(extraits)}")
        paroles = [" ".join(x.split()) for x in re.findall(r"[«“]([^»”]+)[»”]", extrait)]
        paroles = [x for x in paroles if len(x.split()) <= 12]

        def controle(c):
            d, m = [], len(c["recit"].split())
            if not 10 <= m + len(c["replique"].split()) <= MOTS_MAX:
                d.append(f"« recit » fait {m} mots : écris-en entre 14 et {MOTS_MAX - len(c['replique'].split()) - 2}")
            if not en_francais(c["recit"]):
                d.append("« recit » doit être en français")
            if re.search(r"(?i)\b(?:spectateur|extrait|épisode|saison|document|découpage|consigne)", c["recit"]):
                d.append("« recit » parle du document au lieu de raconter l'histoire")
            if any(proches(c["recit"], x) > 0.6 for x in dit):
                d.append("« recit » répète ce qui a déjà été dit : raconte ce que l'extrait apporte de nouveau")
            return d
        c = demander_json(url, modele, CONSIGNE_RECIT.replace("{MOTS}", "15 à 22"),
                          f"DÉJÀ DIT\n{' '.join(dit[-4:]) or '(rien : présente le personnage et le lieu)'}\n\n"
                          f"EXTRAIT {i} SUR {len(extraits)}\n{extrait}\n\nPAROLES POSSIBLES\n"
                          + "\n".join(f"- {x}" for x in paroles),
                          objet(recit={"type": "string", "minLength": 40},
                                replique={"type": "string", "enum": [""] + paroles}), controle)
        phrases = [x.strip() for x in re.findall(r"[^.!?…]+[.!?…]*", re.sub(r"[«»“”\"]", "", c["recit"])) if re.search(r"\w", x)]
        while len(phrases) > 1 and len(" ".join([*phrases, c["replique"]]).split()) > MOTS_MAX:
            phrases.pop()       # sinon la voix serait coupée à la fin du clip
        if any(proches(" ".join(phrases), x) > 0.6 for x in dit):
            print("     Le modèle se répète : les phrases de l'histoire sont reprises telles quelles.")
            phrases, c["replique"] = [], ""
            for ph in re.findall(r"[^.!?…]+[.!?…]*", re.sub(r"[«»“”\"]", "", extrait)):
                if len(" ".join([*phrases, ph]).split()) > MOTS_MAX:
                    break
                phrases.append(ph.strip())
            phrases = phrases or couper_phrase(extrait)[:1]
        dit.append(" ".join(phrases))
        g = [{"texte": x, "cite": False} for x in phrases]
        if c["replique"]:
            g.append({"texte": c["replique"], "cite": True})
        groupes.append([{**x, "titre": "", "source": extrait} for x in g])
    return groupes


def lignes_dites(groupe):
    """Regroupe les phrases qui se suivent et sont dites par la même voix : [(texte, est une parole)]."""
    lignes = []
    for p in groupe:
        if lignes and lignes[-1][1] == p["cite"]:
            lignes[-1] = (f"{lignes[-1][0]} {p['texte']}", p["cite"])
        else:
            lignes.append((p["texte"], p["cite"]))
    return lignes


def duree_parole(mots, voix):
    """Secondes nécessaires pour dire ce nombre de mots, avec une pause à chaque changement de voix."""
    return max(DUREE_MIN, min(DUREE_MAX, math.ceil(mots / MOTS_SECONDE + 0.7 + 0.4 * (voix - 1))))


def duree_case(groupe):
    return duree_parole(sum(len(p["texte"].split()) for p in groupe), len(lignes_dites(groupe)))


def minutage(duree):
    a, b = round(duree / 3), round(duree * 2 / 3)
    return f'"From 0 to {a} seconds, ... From {a} to {b} seconds, ... From {b} to {duree} seconds, ..."'


def noms_cites(texte, noms):
    """Personnages nommés dans le texte, dans l'ordre. « Tantie » suffit pour « Tantie Rosalie »."""
    places = []
    for n in noms:
        autres = {m.lower() for x in noms if x != n for m in re.findall(r"\w+", x)}
        mots = [m for m in re.findall(r"\w{4,}", n) if m.lower() not in autres] or [n]
        places += [(m.start(), n) for mot in mots for m in re.finditer(rf"(?i)\b{re.escape(mot)}\b", texte)]
    return [n for _, n in sorted(places)]


def qui_parle(histoire, phrase, noms):
    """Qui dit cette parole, d'après le texte ; None si le texte ne permet pas de le savoir."""
    morceaux = [" ".join(m.split()) for m in re.split(r"[«»“”\"]", histoire)]
    for k in range(1, len(morceaux), 2):
        if phrase not in morceaux[k]:
            continue
        # « Viens ! » dit Moussa.
        suite = re.match(r"[,\s]*(?:(?:lui|leur|me|nous|se) )?(?:s['’])?[a-zéèê]\w+(?:-t-(?:il|elle))? [^.!?…]*", morceaux[k + 1]) \
            if k + 1 < len(morceaux) else None
        if suite and (n := noms_cites(" ".join(suite.group(0).split()[:7]), noms)):
            return n[0]
        # Bernard crie : « ... »
        annonce = re.split(r"(?<=[.!?…])\s", morceaux[k - 1])[-1]
        if k > 1 and annonce == morceaux[k - 1] and re.match(r"[,\s]*[a-zéè]", annonce) and not annonce.endswith(":"):
            annonce = ""    # « ... » dit Fatou. : concerne la parole d'avant
        if n := noms_cites(annonce, noms):
            return n[0]
        # Elle dit : « ... » : la dernière personne nommée dans le récit
        if re.search(r"(?i)\b(?:il|elle)\b", annonce) and (n := noms_cites(" ".join(morceaux[:k:2]), noms)):
            return n[-1]
        return None
    return None


def mettre_en_scene(url, modele, fiches, groupe, scene, avant="", apres="", precedent=""):
    """Rédige une case, puis assemble les prompts image et vidéo avec le style, les fiches et le récit exact."""
    persos = {p["nom"]: p for p in fiches["personnages"]}
    lieux = {l["nom"]: l["description"] for l in fiches["lieux"]}
    t = {"type": "string", "minLength": 10}
    lignes, duree = lignes_dites(groupe), duree_case(groupe)
    passage = " ".join(f"« {x} »" if cite else x for x, cite in lignes)
    paroles = [x for x, cite in lignes if cite]
    schema = objet(
        indices=t, moment=t, lieu={"type": "string", "enum": list(lieux)},
        personnages=liste(objet(nom={"type": "string", "enum": list(persos)}, pose=t, expression=t), 0, 5),
        cadrage={"type": "string", "enum": CADRAGES}, details=t, action=t, contraintes=t, camera=t, audio=t,
        locuteurs=liste({"type": "string", "enum": list(persos)}, len(paroles), len(paroles)))

    def controle(c):
        d = [f"« {k} » est en français : écris-le en anglais"
             for k in ("indices", "moment", "details", "action", "contraintes", "camera", "audio")
             if en_francais(c[k], persos)]
        d += [f"la pose ou l'expression de {p['nom']} est en français : écris-la en anglais"
              for p in c["personnages"] if en_francais(p["pose"] + " " + p["expression"], persos)]
        if len(c["action"].split()) < 40 or len(re.findall(r"\d to \d", c["action"])) < 2:
            d.append("« action » est trop courte ou sans minutage (From 0 to 2 seconds, ...)")
        if precedent and proches(c["moment"], precedent) > 0.7:
            d.append("« moment » répète l'image de la case précédente : choisis un autre geste, une autre pose, tirés du PASSAGE")
        vus = [p["nom"] for p in c["personnages"]]
        d += [f"{n} agit dans la case mais manque dans « personnages »" for n in persos
              if n not in vus and re.search(rf"\b{re.escape(n)}\b", c["moment"] + " " + c["action"])]
        recit = " ".join(x for x, cite in lignes if not cite)
        cites = list(dict.fromkeys(noms_cites(recit, persos)))
        # « moi, je... » : le narrateur parle de lui, on doit le voir
        if fiches.get("narrateur") in persos and re.search(r"(?i)\b(?:moi|je)\b|\bj['’]", recit):
            cites = list(dict.fromkeys([fiches["narrateur"], *cites]))
        if len(cites) <= 5:
            d += [f"le PASSAGE raconte ce que fait {n} : ajoute-le à « personnages » avec sa pose" for n in cites if n not in vus]
        if len(set(vus)) != len(vus):
            d.append("un personnage est en double dans « personnages »")
        return d
    demande = "FICHES DES PERSONNAGES\n" + "\n".join(f"- {n} : {p['apparence']}" for n, p in persos.items())
    demande += "\n\nLIEUX\n" + "\n".join(f"- {n} : {d}" for n, d in lieux.items())
    if fiches.get("narrateur") in persos:
        demande += f"\n\nNARRATEUR : quand le récit dit « je » ou « moi », c'est {fiches['narrateur']}."
    if scene:
        demande += f"\n\nSCÈNE COMPLÈTE (seulement pour comprendre)\n{scene}"
    if avant:
        demande += f"\n\nJUSTE AVANT (déjà montré)\n{avant}"
    if apres:
        demande += f"\n\nJUSTE APRÈS (pas encore montré)\n{apres}"
    demande += f"\n\nPASSAGE À METTRE EN SCÈNE\n{passage}\n\n"
    if paroles:
        demande += "PAROLES\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(paroles, 1)) + "\n\n"
    demande += "(Rappel : tous les champs en anglais.)"
    consigne = CONSIGNE_CASE.replace("{D}", str(duree)).replace("{MINUTAGE}", minutage(duree))
    c = demander_json(url, modele, consigne, demande, schema, controle)
    voix_de, repliques = iter(c["locuteurs"]), []
    for x, cite in lignes:
        qui_dit = "Narrator"
        if cite:
            propose = next(voix_de)
            qui_dit = qui_parle(fiches["histoire"], x, persos) or propose
        repliques.append({"personnage": qui_dit, "texte": x})
    if len(c["personnages"]) > 2 and "Wide" not in c["cadrage"]:
        c["cadrage"] = "Wide shot at eye level"     # tout le monde doit tenir dans l'image
    for k in ("moment", "details", "action", "audio"):  # une parole citée serait dite en anglais, ou écrite dans l'image
        c[k] = re.sub(r"""[:,]?\s['"“‘][A-Z][^"”]{3,}?[.!?…,]['"”’]""", "", c[k])

    if len(c["audio"].split()) < 4:
        c["audio"] = "Quiet natural ambience of the place, soft footsteps and rustling clothes"

    def net(texte):
        return texte.strip().rstrip(".")
    qui = [f"{p['nom']} ({TEINT}, {net(persos[p['nom']]['apparence'])})" for p in c["personnages"]]
    jeu = [f"{q}: {net(p['pose'])}, {net(p['expression'])}." for q, p in zip(qui, c["personnages"])]
    image = (f"{STYLE_HISTOIRE}. {net(c['cadrage'])}. {net(c['moment'])}.\n\n" + "\n".join(jeu)
             + f"\n\nSetting: {net(lieux[c['lieu']])}. {net(c['details'])}.\n\n"
             f"Every person is {TEINT}, fully dressed in everyday clothes. Drawn 2D cartoon, not a photograph, no text, no speech bubbles.")
    voix = []
    for x in repliques:
        if x["personnage"] == "Narrator":
            voix.append(f'Voice-over, off-screen narrator ({VOIX_NARRATEUR}) says in French: "{x["texte"].strip()}"')
        else:
            voix.append(f'{x["personnage"]} ({net(persos[x["personnage"]]["voix"])}) says in French: "{x["texte"].strip()}"')
    sections = [
        ("Style", f"2D animation in the exact style of the reference image, {STYLE_HISTOIRE}. Smooth, natural "
                  "animation. Faces, skin tones, clothing and colors stay consistent with the reference image."),
        ("Scene", f"{net(lieux[c['lieu']])}. {net(c['details'])}."),
        ("Characters", "\n".join(f"{q}." for q in qui) or "No characters in this shot."),
        ("Action", f"{net(c['action'])}. {net(c['contraintes'])}."), ("Camera", c["camera"]),
        ("Dialogue", "\n".join(voix) or "No dialogue."), ("Audio", c["audio"])]
    return {"titre": groupe[0]["titre"], "duree": duree, "moment": c["moment"], "image": image,
            "video": "\n\n".join(f"{nom}: {contenu.strip()}" for nom, contenu in sections),
            "dialogue": "\n".join(f'{x["personnage"]} : {x["texte"].strip()}' for x in repliques)}


def enregistrer_scenario(cases):
    """Écrit sortie/scenario.json en gardant une copie datée du précédent."""
    fichier = SORTIE / "scenario.json"
    if fichier.exists():
        copie = SORTIE / f"scenario_{time.strftime('%Y%m%d_%H%M%S')}.json"
        shutil.copy(fichier, copie)
        print(f"L'ancien scénario est conservé dans {copie}")
    fichier.write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")


def scenario(fichier=None, nb="auto"):
    if not fichier:
        sys.exit("Usage : python bd_animee.py scenario histoire.txt auto")
    if not Path(fichier).exists():
        sys.exit(f"Fichier introuvable : {fichier}")
    if str(nb).lower() == "auto":
        voulu = None
    elif str(nb).isdigit() and int(nb) > 0:
        voulu = int(nb)
    else:
        sys.exit("Le nombre de cases doit être un entier (ex. 4) ou « auto ».")
    histoire = Path(fichier).read_text(encoding="utf-8")
    url = lmstudio()
    liberer_comfy()   # libère la carte graphique pour le modèle de langage
    modeles = requests.get(f"{url}/models", timeout=10).json()["data"]
    modele = next(m["id"] for m in modeles if "embed" not in m["id"])
    print(f"Modèle utilisé : {modele} ; histoire : {fichier}")
    print("--- Fiches des personnages et des lieux")
    histoire = sans_notes(histoire)
    fiches = preparer_fiches(url, modele, histoire)
    reprendre_personnages({p["nom"]: p for p in fiches["personnages"]})
    for p in fiches["personnages"]:
        print(f"     {p['nom']} : {p['apparence']}")
    print("--- Récit")
    phrases = lire_recit(histoire)
    if not phrases:
        sys.exit(f"Aucune phrase à raconter dans {fichier}.")
    mots = sum(len(p["texte"].split()) for p in phrases)
    if voulu and voulu >= len(phrases):
        voulu = None                    # moins de phrases que de cases demandées
    groupes = grouper(phrases, voulu, CASES_MAX)
    if groupes:
        print(f"     {mots} mots, racontés en entier dans {len(groupes)} cases")
    else:
        print(f"     {mots} mots, trop pour {voulu or CASES_MAX} cases : l'histoire est résumée. Relisez bien le récit :\n"
                  "     le modèle local peut oublier ou déformer des faits.")
        if voulu and (complet := grouper(phrases, None, CASES_MAX)):
            print(f"     Pour la raconter en entier : {len(complet)} cases (mode « auto »).")
        groupes = resumer(url, modele, histoire, voulu or CASES_MAX)
    dits = [" ".join(p["texte"] for p in g) for g in groupes]
    cases = []
    for i, g in enumerate(groupes, 1):
        print(f"--- Case {i}/{len(groupes)} : {dits[i - 1][:70]}")
        scene = g[0].get("source") or " ".join(
            f"« {x} »" if cite else x for x, cite in lignes_dites([p for p in phrases if p["scene"] == g[0]["scene"]]))
        cases.append({"case": i, **mettre_en_scene(url, modele, fiches, g, scene, dits[i - 2] if i > 1 else "",
                                                   dits[i] if i < len(dits) else "",
                                                   cases[-1]["moment"] if cases else "")})
    enregistrer_scenario(cases)
    print(f"\n{len(cases)} cases, soit environ {sum(c['duree'] for c in cases)} secondes de film.")
    print("Relisez sortie/scenario.json, puis : python bd_animee.py images")
    liberer_lmstudio()


def lire_docx(chemin):
    """Texte d'un fichier Word, dans l'ordre (paragraphes et tableaux), ou d'un fichier .txt déjà structuré."""
    if chemin.suffix.lower() == ".txt" and chemin.exists():
        texte = "\n".join(l.strip() for l in chemin.read_text(encoding="utf-8").splitlines() if l.strip())
        return texte or sys.exit("Le document est vide.")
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


PLAN = re.compile(r"(?i)^\s*(?:plan|shot|case)\s*n?°?\s*0*(\d+)\b")
PLANCHE = re.compile(r"(?i)^\s*(?:planche|page)\s*n?°?\s*\d+\b")


def decouper_plans(texte):
    """[(contexte, bloc)] : un bloc par plan, avec l'introduction de sa planche. Sinon le document entier."""
    contexte, blocs, dans_plan, numeros = [], [], False, []
    for ligne in texte.splitlines():
        if PLANCHE.match(ligne):
            contexte, dans_plan, numeros = [ligne], False, []
        elif m := PLAN.match(ligne):
            if m.group(1) in numeros:       # le même numéro deux fois dans une planche : découpage peu sûr
                return [("", texte)], False
            numeros.append(m.group(1))
            blocs.append(("\n".join(contexte), [ligne]))
            dans_plan = True
        elif dans_plan:
            blocs[-1][1].append(ligne)
        else:
            contexte.append(ligne)
    if not blocs:
        return [("", texte)], False
    return [(c, "\n".join(b).strip()) for c, b in blocs], True


def repliques_document(source):
    """Tout ce qui est dit dans un plan, dans l'ordre : [(nom, texte)]. Les cartouches vont au narrateur.
    Deux structures : une rubrique « Dialogues / voix off », ou des lignes « Cartouche : » et « Nom : » sous « On voit : »."""
    partie = re.split(r"(?im)^\s*(?:dialogues?|voix off|répliques?)\b(?!\s*:\s*\S).*$", source, maxsplit=1)
    if len(partie) > 1:
        texte = partie[1]
    elif re.search(r"(?im)^\s*prompt\b", source):
        return []
    else:
        texte = "\n".join(source.splitlines()[1:])      # sans le titre du plan
    dites = []
    for nom, dit in re.findall(r"(?m)^\s*[-•–]?\s*([^:\n«».!?]{1,40}?)\s*:\s*(.+)$", texte):
        if re.match(r"(?i)(?:cartouches?|narrat\w*|récitatifs?|voix[ -]off)\b", nom):
            dites.append(("Narrator", dit.strip()))
        elif not re.match(r"(?i)(?:on voit|images?|décors?|lieu|bruit\w*|audio|sons?|ambiance|musique|notes?|caméra|cadrage|action|"
                          r"style|lumière|durée|prompt|personnages?|description)\b", nom):
            dites.append((re.sub(r"\s*\(.*?\)", "", nom).strip(), dit.strip()))
    return dites


def clips_du_plan(repliques):
    """Répartit les répliques d'un plan en clips assez courts : [[{texte, qui}]]. Aucun mot n'est perdu."""
    phrases = []
    for k, (qui, dit) in enumerate(repliques):
        for ph in re.findall(r"[^.!?…]+[.!?…]*[ »”\"]*", dit):
            phrases += [{"texte": m, "qui": qui, "scene": 0, "para": k}
                        for m in couper_phrase(ph.strip()) if re.search(r"\w", m)]
    return grouper(phrases, None, len(phrases)) if phrases else [[]]


def tours_de_parole(clip):
    """[(qui, langue, texte)] ; les phrases en mooré (õ, ẽ, ɛ...) sont annoncées comme telles."""
    tours = []
    for p in clip:
        langue = "Mooré" if re.search(r"[õẽĩũãɛɩʋɔ]", p["texte"].lower()) else "French"
        if tours and tours[-1][:2] == (p["qui"], langue):
            tours[-1] = (p["qui"], langue, f"{tours[-1][2]} {p['texte']}")
        else:
            tours.append((p["qui"], langue, p["texte"]))
    return tours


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


def demander_plans(url, modele, bloc):
    """Document sans titres de plan : le modèle le découpe lui-même. Garde le meilleur essai."""
    messages = [{"role": "system", "content": CONSIGNE_IMPORT},
                {"role": "user", "content": bloc + "\n\n(Rappel : tous les champs en anglais, sauf « plan » et « texte ».)"}]
    schema = schema_import()
    meilleur, moins = None, None
    for essai in range(3):
        r = requests.post(f"{url}/chat/completions", timeout=1800, json={
            "model": modele, "temperature": 0.4, "messages": messages,
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "plans", "strict": True, "schema": schema}}})
        if not r.ok:
            print("     LM Studio refuse la requête, nouvel essai :", r.text[:200])
            continue
        reponse = r.json()["choices"][0]["message"]["content"]
        try:
            cases = extraire_cases(reponse)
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


def image_reduite(image):
    """Image allégée pour le modèle (les originaux font plusieurs Mo), au format data:."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(image), "-vf", "scale='min(1024,iw)':-2", "-frames:v", "1",
                        "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "3", "-"], capture_output=True)
    genre, donnees = ("jpeg", r.stdout) if r.stdout else (image.suffix.lower().lstrip(".").replace("jpg", "jpeg"), image.read_bytes())
    return f"data:image/{genre};base64,{base64.b64encode(donnees).decode()}"


def preparer_voix(url, modele, noms, texte_doc):
    """Une voix fixe par personnage, la même dans tous les plans."""
    voix = {"Narrator": {"anglais": "Narrator", "voix": VOIX_NARRATEUR}}
    noms = [n for n in dict.fromkeys(noms) if n != "Narrator"]
    if noms:
        t = {"type": "string", "minLength": 3}

        def controle(r):
            return [f"la fiche de {n} est en français : écris-la en anglais" for n, v in zip(noms, r["fiches"])
                    if en_francais(v["voix"], [n]) or re.match(r"(?i)(?:l['’]|le |la |les |une? )", v["anglais"])]
        r = demander_json(url, modele, CONSIGNE_VOIX, f"{texte_doc[:12000]}\n\nCEUX QUI PARLENT\n"
                          + "\n".join(f"{i}. {n}" for i, n in enumerate(noms, 1)),
                          objet(fiches=liste(objet(anglais=t, genre={"type": "string", "enum": ["woman", "man", "girl", "boy"]}, voix={"type": "string", "minLength": 15}), len(noms), len(noms))),
                          controle)
        voix.update(zip(noms, r["fiches"]))
    return voix


def reperer(url, modele, bloc, noms, voix, image):
    """{nom: comment le reconnaître dans l'image}, pour que la bonne personne remue les lèvres."""
    if not noms or not image:
        return {}
    tous = {m.lower() for n, v in voix.items() if n != "Narrator" for m in (n, v["anglais"])}

    def nomme(x):
        return any(re.search(rf"(?i)\b{re.escape(m)}\b", x) for m in tous)

    def bon_genre(n, x):
        """Le premier genre cité doit être le sien : « the man... » ne peut pas être Marguerite."""
        g = re.search(r"(?i)\b(woman|lady|girl|man|elder|boy)\b", x)
        g = {"lady": "woman", "elder": "man"}.get(g.group(1).lower(), g.group(1).lower()) if g else ""
        return g == voix[n]["genre"]

    reperes = {}
    for n in noms:      # un par un : avec une liste, le modèle échange les personnages
        def controle(r):
            x, d = r["repere"], []
            if not bon_genre(n, x):
                d.append(f"« {x} » n'est pas {n} : cherche dans l'image « {voix[n]['genre']} »")
            if nomme(" ".join(x.split()[:5])):
                d.append(f"« {x} » contient un nom : décris seulement ce qu'on voit")
            if en_francais(x):
                d.append(f"« {x} » est en français : écris-le en anglais")
            if x.lower() in (y.lower() for y in reperes.values()):
                d.append(f"« {x} » est déjà quelqu'un d'autre")
            return d
        r = demander_json(url, modele, CONSIGNE_REPERES, f"{bloc}\n\nDans l'image, où est {n} ({voix[n]['genre']}) ?",
                          objet(repere={"type": "string", "minLength": 15}), controle, image_reduite(image))
        x = r["repere"].strip().rstrip(".")
        if bon_genre(n, x) and not nomme(" ".join(x.split()[:5])):     # sinon, mieux vaut le nom seul
            for m in sorted(tous, key=len, reverse=True):
                x = re.sub(rf"(?i)\b{re.escape(m)}\b", "another person", x)
            reperes[n] = x
    return reperes


def animer_plan(url, modele, contexte, bloc, clip, voix, reperes, image, partie, nb_parties, avant):
    """Un clip d'un plan importé : le modèle décrit l'animation, le code ajoute le style et le texte exact."""
    tours = tours_de_parole(clip)
    duree = duree_parole(sum(len(p["texte"].split()) for p in clip), max(1, len(tours))) if clip else 5
    parlent = [q for q in dict.fromkeys(q for q, _, _ in tours) if q != "Narrator"]
    noms = [*voix, *(v["anglais"] for v in voix.values())]
    t = {"type": "string", "minLength": 12}
    vu = " ".join(l for l in bloc.splitlines() if re.match(r"(?i)\s*on voit", l))
    presents = [n for n in dict.fromkeys(noms_cites(vu, [n for n in voix if n != "Narrator"]))]
    champs = ("image", "scene", "characters", "action", "contraintes", "camera", "audio")
    schema = objet(**{k: t for k in champs})
    camera_libre = re.search(r"(?i)caméra|rapprochement|zoom|recul de|panoramique|travelling", bloc)

    def controle(c):
        d = [f"« {k} » est en français : écris-le en anglais" for k in champs if k != "audio" and en_francais(c[k], noms)]
        d += [f"{n} est dans l'image mais manque dans « characters »" for n in presents
              if not re.search(rf"(?i)\b{re.escape(voix[n]['anglais'].split()[-1])}\b", c["characters"])]
        if not parlent and re.search(r"(?i)\b(?:speaks?|speaking|says|saying|talks?|talking)\b", c["action"]):
            d.append("« action » fait parler quelqu'un, alors qu'on n'entend que le narrateur : bouches fermées, gestes et regards")
        if not camera_libre and re.search(r"(?i)camera[^.]*\b(?:pull|pan|zoom|mov|push|tilt|shift)(?!\w*ment)", c["action"]) \
                and not re.search(r"(?i)camera[^.]*(?:not|without|no )", c["action"]):
            d.append("« action » déplace la caméra : elle est fixe")
        # l'image montre des gens assis : un cartouche au passé ne doit pas les faire se lever
        if re.search(r"(?i)\bassis|accroupi|genou", vu) and re.search(
                r"(?i)\b(?:stands? up|gets? up|approach(?:es|ing)?|gets? closer|rises? (?:from|to|slowly)|(?:slowly|gently) rises?|walks?|walking|crosses|enters?|leaves the)\b", c["action"]):
            d.append("« action » fait marcher ou se lever quelqu'un : dans l'image l'action est déjà faite, chacun reste à sa place")
        if len(c["action"].split()) < 40 or len(re.findall(r"\d to \d", c["action"])) < 2:
            d.append("« action » est trop courte ou sans minutage (From 0 to 2 seconds, ...)")
        if avant and proches(c["action"], avant) > 0.8:
            d.append("« action » répète l'animation précédente : fais avancer les gestes avec le PASSAGE")
        if re.search(r"(?i)rapprochement|zoom avant", bloc) and not re.search(r"(?i)push|zoom.{0,6}in|closer", c["camera"]):
            d.append('« camera » doit être un rapprochement : "Slow push-in ..."')
        if re.search(r"(?i)recul de|zoom arrière", bloc) and not re.search(r"(?i)pull|zoom.{0,6}out|back", c["camera"]):
            d.append('« camera » doit être un recul : "Slow pull-back ..."')
        return d
    demande = (f"CONTEXTE\n{contexte}\n\n" if contexte else "") + f"PLAN COMPLET\n{bloc}\n\n"
    if avant:
        demande += (f"Ce plan est animé en {nb_parties} morceaux qui s'enchaînent. Voici le morceau {partie}. "
                    "Les personnages sont toujours à la même place. Montre de nouveaux gestes, "
                    "ceux qui vont avec le PASSAGE, pas ceux du début du plan.\n\n")
    demande += "PASSAGE DIT PENDANT L'ANIMATION\n" + ("\n".join(
        f"{'Voix off du narrateur' if q == 'Narrator' else q} : {x}" for q, _, x in tours) or "(personne ne parle)")
    if reperes:
        demande += "\n\nPERSONNAGES DANS L'IMAGE\n" + "\n".join(f"- {voix[q]['anglais']} : {x}" for q, x in reperes.items())
    demande += f"\n\nQUI PARLE À L'IMAGE : {', '.join(voix[q]['anglais'] for q in parlent) or 'personne, toutes les bouches sont fermées'}\n(Rappel : tous les champs en anglais.)"
    consigne = CONSIGNE_PLAN.replace("{D}", str(duree)).replace("{MINUTAGE}", minutage(duree))
    c = demander_json(url, modele, consigne, demande, schema, controle, image_reduite(image) if image else None)
    if re.search(r"(?i)\bassis|accroupi|genou", vu):
        c["contraintes"] += (" Everyone stays in place for the whole shot: seated people remain seated, kneeling or crouching "
                             "people remain kneeling or crouching.")
    if not camera_libre:
        c["camera"] = "Static camera. The framing stays exactly the same as in the reference image."
        c["action"] = re.sub(r"(?i)\bthe camera\b[^.,;]*?\b(?:pull|pan|zoom|mov|push|tilt|shift|follow)[^.,;]*", "the framing stays still", c["action"])
    if not parlent:                     # seul le narrateur parle : personne ne remue les lèvres
        for mot, calme in ((r"speaks?|talks?|says", "looks on quietly"), (r"speaking|talking|saying", "looking on quietly")):
            c["action"] = re.sub(rf"(?i)\b(?:{mot})\b", calme, c["action"])
    for k in ("action", "audio"):       # une parole citée ici serait dite en anglais dans la vidéo
        c[k] = re.sub(r"""[:,]?\s['"“‘][A-Z][^"”]{3,}?[.!?…,]['"”’]""", "", c[k])
    # le modèle y recopie souvent les paroles : elles seraient dites deux fois
    bruits = [x for x in re.findall(r"[^.]+\.?", c["audio"])
              if not re.search(r"(?i)voice|narrat|dialogue|spoken|speak|speech|words|\bsay|audio|sound effects|implied", x) and not en_francais(x)
              and (re.search(r"(?i)musique", bloc) or not re.search(r"(?i)music", x))]
    c["audio"] = "".join(bruits).strip() or "Quiet natural ambience of the place shown in the image."
    if re.match(r"(?i)no characters", c["characters"]) and re.search(r"(?i)\b(?:people|villagers|women|men|children)\b", c["action"]):
        c["characters"] = "Only the small background figures already visible in the reference image."
    for n in presents:      # un personnage oublié serait « cherché » hors champ par la vidéo
        if reperes.get(n) and not re.search(rf"(?i)\b{re.escape(voix[n]['anglais'].split()[-1])}\b", c["characters"]):
            c["characters"] += f"\n{voix[n]['anglais']}: {reperes[n]}."
    if not camera_libre:
        c["characters"] += ("\nOnly the people already visible in the reference image are present, all of them stay in view, "
                            "and nobody else appears.")
    dites = []
    for q, langue, x in tours:
        v = voix[q]
        debut = (f"Voice-over, off-screen narrator ({v['voix']})" if q == "Narrator" else
                 f"{v['anglais']}{', ' + reperes[q] if reperes.get(q) else ''} ({v['voix'].strip().rstrip('.')})")
        dites.append(f'{debut} says in {langue}: "{x}"')
    if tours and not parlent:
        dites.append("Nobody on screen speaks: every character keeps the mouth closed.")
    sections = [("Style", STYLE_VIDEO.replace("{STYLE}", STYLE)), ("Scene", c["scene"]), ("Characters", c["characters"]),
                ("Action", f"{c['action'].strip()} {c['contraintes'].strip()}"), ("Camera", c["camera"]),
                ("Dialogue", "\n".join(dites) or "No dialogue."), ("Audio", c["audio"])]
    return {"plan": bloc.splitlines()[0].strip() + (f" ({partie}/{nb_parties})" if nb_parties > 1 else ""),
            "duree": duree, "image": c["image"],
            "video": "\n\n".join(f"{nom}: {contenu.strip()}" for nom, contenu in sections),
            "dialogue": "\n".join(f"{'Narrateur' if q == 'Narrator' else q} : {x}" for q, _, x in tours)}, c["action"]


def importer(fichier=None):
    """Scénario depuis un fichier Word : vos images sont fournies, rien n'est généré."""
    if not fichier:
        sys.exit("Usage : python bd_animee.py importer plan.docx")
    texte_doc = lire_docx(Path(fichier))
    url = lmstudio()
    liberer_comfy()   # libère la carte graphique pour le modèle de langage
    modeles = requests.get(f"{url}/models", timeout=10).json()["data"]
    modele = next(m["id"] for m in modeles if "embed" not in m["id"])
    print(f"Modèle utilisé : {modele} ; document : {fichier} ({len(texte_doc)} caractères)")
    blocs, un_seul = decouper_plans(texte_doc)
    cases = []
    if un_seul:
        dits = [repliques_document(bloc) for _, bloc in blocs]
        print(f"     {len(blocs)} plans, {sum(q == 'Narrator' for d in dits for q, _ in d)} cartouches ou narrations, "
              f"{sum(q != 'Narrator' for d in dits for q, _ in d)} répliques")
        voix = preparer_voix(url, modele, [q for d in dits for q, _ in d], texte_doc)
        reprendre_personnages({n: v for n, v in voix.items() if n != "Narrator"})
        for nom, v in voix.items():
            print(f"     Voix de {nom} : {v['voix']}")
        for n, ((contexte, bloc), dit) in enumerate(zip(blocs, dits), 1):
            image, clips, avant = trouver_image_case(n, True), clips_du_plan(dit), ""
            print(f"--- {bloc.splitlines()[0][:70]} ({n}/{len(blocs)}) : {len(clips)} clip(s)"
                  + (f", image {image}" if image else ", sans image : texte seul"))
            vu = " ".join(l for l in bloc.splitlines() if re.match(r"(?i)\s*on voit", l))
            connus = [q for q in voix if q != "Narrator"]
            reperes = reperer(url, modele, bloc, [q for q in dict.fromkeys([q for q, _ in dit] + noms_cites(vu, connus))
                                                  if q != "Narrator"], voix, image)
            for q, x in reperes.items():
                print(f"     {q} : {x}")
            for k, clip in enumerate(clips, 1):
                case, avant = animer_plan(url, modele, contexte, bloc, clip, voix, reperes, image, k, len(clips), avant)
                cases.append({**case, "plan_image": n, "suite": k > 1})
    else:
        print("--- Document entier (aucun titre « Plan 1 », « Plan 2 »... reconnu)")
        cases = demander_plans(url, modele, texte_doc)
        if not cases:
            sys.exit("Le modèle n'a pas produit de JSON valide. Réessayez, ou prenez un modèle plus grand.")
    for i, c in enumerate(cases, 1):
        c["case"] = i
        c["image_fournie"] = True
        c.setdefault("plan", f"Plan {i}")
    enregistrer_scenario(cases)
    print(f"\n{len(cases)} clips, soit environ {sum(c.get('duree', 5) for c in cases)} secondes de film.")
    print("Images à fournir (dossier plans/) :")
    for c in cases:
        n = c.get("plan_image", c["case"])
        if not c.get("suite"):
            print(f"  {re.sub(r' [(]1/[0-9]+[)]$', '', c['plan'])} -> {trouver_image_case(n, True) or f'plans/plan_{n:02d}.png (absente)'}")
    print("Relisez sortie/scenario.json, ajoutez vos images, puis : python bd_animee.py videos")
    liberer_lmstudio()


def images(seulement=None):
    liberer_comfy()
    taille = taille_video()
    for c in choisir(lire_cases(), seulement):
        if c.get("image_fournie"):
            print(f"--- Case {c['case']} : scénario importé du Word, votre image de plans/ sera utilisée. "
                  "Pour générer des images : python bd_animee.py scenario histoire.txt auto")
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


def ressemblance(a, b):
    """Ressemblance de deux images (1 = identiques), au format de la vidéo."""
    l, h = taille_video() or (1024, 576)
    f = f"scale={l}:{h}:force_original_aspect_ratio=increase,crop={l}:{h},scale=128:72,format=gray"
    r = subprocess.run(["ffmpeg", "-i", str(a), "-i", str(b), "-filter_complex", f"[0]{f}[x];[1]{f}[y];[x][y]ssim",
                        "-f", "null", "-"], capture_output=True, text=True).stderr
    m = re.search(r"All:([\d.]+)", r)
    return float(m.group(1)) if m else 0


def image_suivante(n, originale):
    """Départ du clip n quand un plan est animé en plusieurs clips : la dernière image du clip d'avant, pour un
    enchaînement sans coupure, ou votre image si ce clip s'en est trop éloigné (l'erreur se propagerait)."""
    clip, image = SORTIE / f"clip_{n - 1:02d}.mp4", SORTIE / f"suite_{n:02d}.png"
    if not clip.exists() or not originale:
        return originale
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-sseof", "-0.5", "-i", str(clip), "-update", "1", str(image)], check=True)
    if ressemblance(originale, image) < RESSEMBLANCE_MIN:
        print("     (le clip précédent s'est éloigné de votre dessin : on repart de votre image)")
        return originale
    return image


def videos(seulement=None):
    liberer_comfy()
    signaler_occupants()
    for c in choisir(lire_cases(), seulement):
        numero = c.get("plan_image", c["case"])
        image = trouver_image_case(numero, c.get("image_fournie", False))
        if c.get("suite"):
            image = image_suivante(c["case"], image)
        if not image:
            if c.get("image_fournie"):
                sys.exit(f"Image du plan {numero} absente : placez-la dans plans/ "
                         f"(plan_{numero:02d}.png).")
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
        duree = noeud(wf, "Duration", False)
        if c.get("duree") and duree:
            duree["value"] = c["duree"]     # le temps de dire toute la narration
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