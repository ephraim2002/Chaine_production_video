# BD animée

`bd_animee.py` transforme une histoire ou un scénario Word en bande dessinée animée, avec voix et ambiance sonore en français. Tout tourne en local :

| Étape | Outil |
|---|---|
| Écriture du scénario | LM Studio (modèle de langage) |
| Création des images | ComfyUI + Z-Image Turbo |
| Animation, voix et sons | ComfyUI + LTX-2.3 |
| Assemblage du film | FFmpeg |

Il y a deux façons de faire un film :

| | Mode histoire | Mode Word |
|---|---|---|
| Vous fournissez | un texte (`.txt`) | un document (`.docx`) et vos dessins |
| Images | générées dans un style BD | les vôtres |
| Commandes | `scenario` → `images` → `videos` → `montage` | `importer` → `videos` → `montage` |

## L'atelier : l'interface graphique

```bash
source .venv/bin/activate
python interface.py
```

L'atelier s'ouvre dans le navigateur, à l'adresse `http://127.0.0.1:8420`. Il ne demande ni compte ni internet, et n'est accessible que depuis cet ordinateur. Laissez le terminal ouvert ; `Ctrl+C` ferme l'atelier.

Le travail est rangé ainsi :

- un **projet** réunit des planches, avec un style, des personnages et un film complet ;
- une **planche** a son récit, ses dessins (facultatifs), ses cases et son film ;
- une **case** a son texte, sa durée, sa mise en scène, son image, son clip et leurs versions précédentes.

**Faire un film**

1. Créez un projet, puis une planche : à partir d'un récit, ou à partir de vos dessins.
2. Écrivez le récit, ou importez un `.docx` ou un `.txt`. Le panneau de droite montre aussitôt le nombre de cases, la durée et les problèmes à corriger. Un document qui contient « Planche 1 », « Planche 2 »… peut créer une planche pour chacune.
3. En mode dessins, déposez vos images dans l'onglet **Dessins**.
4. Cliquez sur le bouton jaune : c'est toujours la prochaine étape. **Tout produire…** enchaîne toutes les étapes qui manquent, après avoir annoncé le temps estimé.
5. Dans **Cases**, ouvrez une case pour corriger un texte, changer la durée ou refaire l'image ou le clip. La version précédente est gardée et peut être remise.
6. Regardez et téléchargez le film dans **Film**. **Film complet**, dans le projet, met toutes les planches bout à bout.

**Bon à savoir**

- Une seule production tourne à la fois. La barre du bas montre l'avancement et permet d'arrêter ; ce qui est terminé est gardé.
- « À refaire » signale une image ou un clip qui ne correspond plus au texte. **C'est bon comme ça** l'accepte tel quel.
- Un nouveau scénario range les anciennes images et les anciens clips dans `sortie/versions/`, dans le dossier de la planche.
- Les projets sont dans `projets/`, en fichiers ordinaires, jamais envoyés sur GitHub. Les suppressions vont dans `projets/.corbeille/`, que vous pouvez vider à la main.
- Pour reprendre un film fait dans le terminal, cliquez sur **Le reprendre ici** à l'accueil.
- Si le port est pris : `python interface.py --port 9000`.

La suite de ce document décrit l'installation et l'utilisation dans le terminal, qui reste possible.

## Fonctionnalités

**Mode histoire**
- Raconte toute l'histoire en voix off, avec un nombre de cases calculé automatiquement ou choisi par vous.
- Prépare une fiche par personnage et par lieu, pour garder les mêmes visages et les mêmes tenues.
- Écarte les notes de travail du texte et affiche ce qui n'est pas raconté.
- Génère les images dans un style de bande dessinée constant, au format de la vidéo.

**Mode Word**
- Comprend deux structures de document (voir plus bas).
- Fait lire les cartouches par un narrateur et les répliques par les personnages, avec le texte exact du document.
- Découpe un plan long en plusieurs clips qui s'enchaînent.
- Donne à chaque personnage la même description de voix dans tout le film.

**Dans les deux modes**
- Adapte la durée de chaque clip au texte à dire (4 à 10 secondes).
- Permet de refaire un seul clip ou de reprendre après une interruption.
- Signale les programmes qui occupent la carte graphique et réessaie une fois si la mémoire manque.
- Garde une copie datée de l'ancien scénario à chaque nouveau scénario.

## Installation

Il faut Python 3, [FFmpeg](https://ffmpeg.org), [LM Studio](https://lmstudio.ai) et [ComfyUI](https://github.com/comfyanonymous/ComfyUI). Le projet est utilisé sous Linux avec une carte NVIDIA de 8 Go et 32 Go de mémoire vive.

### 1. Le script

```bash
git clone https://github.com/ephraim2002/Chaine_production_video.git
cd Chaine_production_video
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Lancez toujours les commandes depuis ce dossier, après `source .venv/bin/activate`.

### 2. LM Studio

1. Téléchargez un modèle. Le mode Word demande un modèle qui lit les images ; le projet a été testé avec `qwen2.5-vl-7b-instruct`.
2. Démarrez le serveur : **Developer > Local API server**. Le script essaie les ports 1234 puis 1235. Pour une autre adresse : `export LMSTUDIO_URL=http://localhost:PORT/v1`.

Le script prend le premier modèle de la liste du serveur. Il affiche son nom au début de `scenario` et de `importer`.

### 3. ComfyUI

Placez ces fichiers dans le dossier `models/` de ComfyUI, puis démarrez-le (adresse attendue : `http://127.0.0.1:8188`).

| Dossier | Fichiers |
|---|---|
| `diffusion_models/` | `z_image_turbo_bf16.safetensors` |
| `checkpoints/` | `ltx-2.3-22b-dev-fp8.safetensors` |
| `text_encoders/` | `qwen_3_4b.safetensors`<br>`gemma_3_12B_it_fp4_mixed.safetensors` |
| `vae/` | `ae.safetensors` |
| `loras/` | `ltx_2.3_22b_distilled_1.1_lora_dynamic_fro09_avg_rank_111_bf16.safetensors`<br>`gemma-3-12b-it-abliterated_lora_rank64_bf16.safetensors` |
| `latent_upscale_models/` | `ltx-2.3-spatial-upscaler-x2-1.1.safetensors` |

### 4. Contrôle

```bash
python bd_animee.py verifier
```

Corrigez les lignes marquées `[!!]`, puis relancez jusqu'à lire « Tout est prêt. »

## Mode histoire : à partir d'un texte

1. Écrivez l'histoire dans un fichier texte, par exemple `histoire.txt`.
2. Créez le scénario :
   ```bash
   python bd_animee.py scenario histoire.txt auto   # toute l'histoire, nombre de cases calculé
   python bd_animee.py scenario histoire.txt 8      # 8 cases
   ```
   Si l'histoire est trop longue pour le nombre de cases demandé (ou dépasse 60 cases en mode `auto`), elle est résumée. Le script vous prévient : relisez alors bien le récit.
3. Relisez `sortie/scenario.json` et corrigez-le si besoin.
4. Créez les images, puis regardez-les dans `sortie/` :
   ```bash
   python bd_animee.py images
   ```
5. Créez les clips et le film :
   ```bash
   python bd_animee.py videos
   python bd_animee.py montage
   ```

## Mode Word : à partir de vos dessins

### 1. Préparer le document

Chaque plan commence par un titre « Plan 1 », « Plan 2 », etc. Deux structures sont reconnues.

**Avec cartouches**

```text
Planche 1 : Le marché
Une phrase d'introduction sur le lieu et l'époque.

Plan 1 : L'arrivée
On voit : la place du marché, le matin. Awa porte un panier. Moussa est assis sous un arbre.
Cartouche : Ce matin-là, tout le village s'était réuni.
Awa : Bonjour, Moussa !
Moussa : Bonjour, Awa. Assieds-toi.
```

**Avec rubriques**

```text
Plan 01 — L'arrivée
Prompt positif — français
Les feuilles de l'arbre bougent doucement. Awa avance vers Moussa.
Prompt négatif
Déformation des visages, mouvement brusque.
Dialogues / voix off
Narrateur : Ce matin-là, tout le village s'était réuni.
Awa : Bonjour, Moussa !
Bruitages : voix lointaines, oiseaux.
```

- Une réplique s'écrit sur une ligne : `Nom : texte`.
- `Cartouche :`, `Narrateur :` et `Voix off :` sont lus par le narrateur. Les cartouches sont entendus, pas affichés à l'écran.
- Dans « On voit », nommez chaque personnage et dites où il se trouve : l'animation sera plus fidèle.

### 2. Placer les images

Mettez une image par plan directement dans `plans/` : `plan_1.png`, `plan_2.png`, etc. (`.png`, `.jpg`, `.jpeg` ou `.webp`). Le numéro suit l'ordre des plans dans le document. S'il y a plusieurs planches, la numérotation des images continue d'une planche à l'autre.

Utilisez de préférence des images au format 16:9 : les autres sont recadrées au centre.

### 3. Lancer

```bash
python bd_animee.py importer plan.docx
```

Placez les images avant cette étape, car le modèle les regarde pour situer les personnages. Vérifiez ensuite :
- les lignes `Nom : description` affichées dans le terminal, car le modèle confond parfois deux personnages ;
- le fichier `sortie/scenario.json`, où vous pouvez corriger le champ `video`.

Puis :

```bash
python bd_animee.py videos
python bd_animee.py montage
```

La commande `images` ne sert pas dans ce mode.

## Toutes les commandes

| Commande | Effet |
|---|---|
| `verifier` | contrôle l'installation |
| `scenario histoire.txt auto` | scénario de toute l'histoire |
| `scenario histoire.txt 8` | scénario en 8 cases |
| `importer plan.docx` | scénario depuis un document Word |
| `images` | crée toutes les images (mode histoire) |
| `videos` | crée tous les clips |
| `montage` | assemble les clips dans `sortie/film.mp4` |

`images` et `videos` acceptent un numéro :

| Exemple | Effet |
|---|---|
| `videos 12` | le clip 12 seulement |
| `videos 12-` | du clip 12 à la fin |
| `videos 12-14` | les clips 12 à 14 |
| `videos 2,5,9` | les clips 2, 5 et 9 |

En mode Word, ce numéro est celui du **clip** et non celui du plan, car un plan long donne plusieurs clips. Si vous refaites un clip, refaites aussi les suivants du même plan : chacun part de la dernière image du précédent.

## Fichiers créés dans `sortie/`

| Fichier | Contenu |
|---|---|
| `scenario.json` | le scénario en cours, modifiable |
| `scenario_DATE_HEURE.json` | les anciens scénarios |
| `case_01.png`… | les images générées (mode histoire) |
| `clip_01.mp4`… | les clips |
| `suite_03.png`… | l'image de départ d'un clip qui en continue un autre |
| `film.mp4` | le film |

**Images, clips et film sont remplacés à chaque nouvelle génération.** Copiez dans un autre dossier ceux que vous voulez garder. Après un nouveau scénario, recréez tous les clips avant `montage`, sinon d'anciens clips peuvent se retrouver dans le film.

## Réglages

Ils se trouvent au début de `bd_animee.py` :

| Réglage | Rôle |
|---|---|
| `STYLE_HISTOIRE`, `TEINT` | style des images générées, apparence des personnages |
| `STYLE` | description du style de vos dessins (mode Word) |
| `VOIX_NARRATEUR` | voix du narrateur |
| `MOTS_CASE`, `MOTS_MAX` | quantité de texte par clip |
| `DUREE_MIN`, `DUREE_MAX` | durée des clips, en secondes |
| `CASES_MAX` | nombre maximal de cases en mode `auto` |

La taille de la vidéo (1024 x 576) se règle dans `workflow_video.json`, nœuds « Width » et « Height ». Si vous remplacez un workflow, exportez-le depuis ComfyUI avec **Workflow > Export (API)**.

## En cas de problème

| Message ou problème | Solution |
|---|---|
| « LM Studio ne répond pas » | Démarrez le serveur local de LM Studio. |
| « Mémoire de la carte graphique insuffisante » ou « VRAM grow failed » | Fermez les programmes signalés, par exemple un lecteur vidéo, puis reprenez avec `videos N-`. Si l'erreur revient, redémarrez ComfyUI. |
| « Image du plan N absente » | Ajoutez `plan_N.png` dans `plans/`. |
| « Clips manquants » | Créez-les avec `videos N`, puis relancez `montage`. |
| « est au format normal » | Exportez de nouveau le workflow avec **Export (API)**. |
| Un clip est raté | Relancez `videos N` : le résultat change à chaque essai. Si le défaut revient, corrigez le champ `video` du scénario. |

## Limites connues

- Les phrases en mooré sont mal prononcées ; mieux vaut enregistrer une vraie voix.
- La caméra peut glisser légèrement, même quand le scénario demande un plan fixe.
- Comptez environ 2 minutes 30 par clip avec une carte de 8 Go.
