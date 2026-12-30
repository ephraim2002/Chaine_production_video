"use strict";
/* Atelier BD animée. Une page, sans bibliothèque : l'état vient du serveur, l'écran est redessiné par différence. */

// ---------- petits outils ----------
const $ = (s, d = document) => d.querySelector(s);
const brut = html => ({ html });
const echapper = t => String(t).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const rendu = v => v == null || v === false || v === true ? "" : Array.isArray(v) ? v.map(rendu).join("") : v.html !== undefined ? v.html : echapper(v);
const h = (morceaux, ...v) => brut(morceaux.reduce((r, m, i) => r + rendu(v[i - 1]) + m));
const pl = (n, mot, plusieurs) => `${n} ${n > 1 ? plusieurs || mot + "s" : mot}`;
const encore = (n) => n > 1 ? "s" : "";

function duree(s) {
  s = Math.round(s);
  if (s < 60) return `${s} s`;
  if (s < 3600) { const m = Math.floor(s / 60), r = s % 60; return m < 10 && r ? `${m} min ${String(r).padStart(2, "0")}` : `${Math.round(s / 60)} min`; }
  const m = Math.round(s / 60);
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}`;
}
const attente = s => s < 50 ? "moins d'une minute" : `environ ${s < 3600 ? Math.max(1, Math.round(s / 60)) + " min" : duree(s)}`;
const go = mio => (mio / 1024).toFixed(1).replace(".", ",");
const quand = t => new Date(t * 1000).toLocaleString("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

async function api(methode, chemin, corps, options = {}) {
  const fichier = corps instanceof Blob;
  let r;
  try {
    r = await fetch("/api" + chemin, {
      method: methode, keepalive: options.keepalive,
      headers: fichier || corps === undefined ? {} : { "Content-Type": "application/json" },
      body: corps === undefined ? undefined : fichier ? corps : JSON.stringify(corps) });
  } catch { throw new Error("L'atelier ne répond plus. Vérifiez que « python interface.py » tourne encore dans le terminal."); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.erreur || "L'atelier n'a pas pu répondre.");
  return d;
}

function avis(texte, erreur) {
  const p = document.createElement("p");
  p.textContent = texte;
  if (erreur) p.className = "erreur";
  $("#avis").append(p);
  setTimeout(() => p.remove(), erreur ? 9000 : 3500);
}

/* Met à jour l'écran sans perdre la saisie, la sélection ni la vidéo en lecture. */
function morph(cible, neuf) {
  const a = [...cible.childNodes], b = [...neuf.childNodes];
  const cle = n => n.nodeType === 1 ? n.dataset.cle || n.id || null : null;
  const parCle = new Map(a.filter(cle).map(n => [cle(n), n]));
  let curseur = cible.firstChild;
  for (const n of b) {
    const k = cle(n);
    let vieux = k ? parCle.get(k) : curseur;
    if (!k) while (vieux && cle(vieux)) vieux = vieux.nextSibling;
    if (vieux && vieux.nodeType === n.nodeType && vieux.nodeName === n.nodeName) {
      if (vieux !== curseur) cible.insertBefore(vieux, curseur); else curseur = curseur.nextSibling;
      if (n.nodeType === 3) { if (vieux.data !== n.data) vieux.data = n.data; } else if (n.nodeType === 1) morphElement(vieux, n);
      vieux._garde = true;
    } else {
      const c = n.cloneNode(true);
      c._garde = true;
      cible.insertBefore(c, curseur);
    }
  }
  for (const n of [...cible.childNodes]) if (n._garde) delete n._garde; else n.remove();
}
function morphElement(a, b) {
  for (const { name } of [...a.attributes]) if (!b.hasAttribute(name) && !(a.nodeName === "DETAILS" && name === "open")) a.removeAttribute(name);
  for (const { name, value } of b.attributes) if (a.getAttribute(name) !== value) a.setAttribute(name, value);
  const saisie = a === document.activeElement || saisies.has(a.dataset.sauve);
  if (a.nodeName === "TEXTAREA") { if (!saisie && a.value !== b.value) a.value = b.value; return; }
  if (a.nodeName === "INPUT") {
    if (a.type === "radio" || a.type === "checkbox") a.checked = b.checked;
    else if (a.type !== "file" && !saisie && a.value !== b.value) a.value = b.value;
    return;
  }
  if (a.nodeName === "SELECT") { morph(a, b); if (!saisie) a.value = b.value; return; }
  morph(a, b);
}
function poser(el, contenu) {
  const t = document.createElement("template");
  t.innerHTML = rendu(contenu);
  morph(el, t.content);
}

// ---------- enregistrement automatique ----------
const saisies = new Map();       // clé -> { minuteur, envoyer }
function plusTard(cle, envoyer, delai = 700) {
  clearTimeout(saisies.get(cle)?.minuteur);
  saisies.set(cle, { envoyer, minuteur: setTimeout(() => vider(cle), delai) });
}
async function vider(cle, keepalive) {
  const s = saisies.get(cle);
  if (!s) return;
  clearTimeout(s.minuteur);
  try {
    await s.envoyer(keepalive);
    if (saisies.get(cle) === s) { saisies.delete(cle); enregistre(); }
  } catch (e) {
    if (saisies.get(cle) === s) saisies.delete(cle);
    avis(e.message, true);
  }
}
const toutVider = () => Promise.all([...saisies.keys()].map(c => vider(c)));
let minuteurOk;
function enregistre() {
  const e = $("#enregistre");
  if (!e) return;
  e.textContent = "Enregistré";
  clearTimeout(minuteurOk);
  minuteurOk = setTimeout(() => { const x = $("#enregistre"); if (x) x.textContent = ""; }, 2500);
}
addEventListener("beforeunload", e => { if (saisies.size) { [...saisies.keys()].forEach(c => vider(c, true)); e.preventDefault(); } });

// ---------- état ----------
const S = { route: {}, projets: null, projet: null, planche: null, travaux: [], systeme: null, analyse: null, revision: -1, coupe: false,
  ui: { file: false, journal: null, vue: "clip", versions: null, vus: null } };

function lireRoute() {
  const m = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  if (m[0] !== "p" || !m[1]) return { page: "accueil" };
  if (["planches", "personnages", "style", "film"].includes(m[2]) || !m[2]) return { page: "projet", p: m[1], onglet: m[2] || "planches" };
  return { page: "planche", p: m[1], q: m[2], onglet: m[3] || null, n: m[4] ? +m[4] : null };
}
const lienPlanche = (onglet, n) => `#/p/${S.route.p}/${S.route.q}/${onglet}${n ? "/" + n : ""}`;
const base = () => `/projets/${S.route.p}/planches/${S.route.q}`;

async function charger() {
  const r = S.route;
  try {
    if (r.page === "accueil") { const d = await api("GET", "/projets"); S.projets = d.projets; S.existant = d.existant; S.projet = S.planche = null; }
    else {
      const [projet, planche] = await Promise.all([api("GET", `/projets/${r.p}`), r.page === "planche" ? api("GET", `/projets/${r.p}/planches/${r.q}`) : null]);
      if (r !== S.route) return;
      S.projet = projet;
      S.planche = planche;
      if (planche && !r.onglet) r.onglet = planche.film_url && planche.film === "ok" ? "film" : planche.nb_cases ? "cases" : "recit";
      if (planche) await analyser(planche.texte, planche.mode, planche.cases_voulues);
      if (planche && r.onglet === "cases" && r.n) await chargerVersions();
      else S.ui.versions = null;
    }
    S.probleme = null;
  } catch (e) { S.probleme = e.message; }
}
async function chargerVersions() {
  const { n } = S.route, t = S.ui.vue;
  S.ui.versions = S.planche.mode === "dessins" && t === "image" ? [] : (await api("GET", `${base()}/versions/${t}/${n}`)).versions;
}
let cleAnalyse = null;
async function analyser(texte, mode, voulues) {
  const cle = JSON.stringify([texte, mode, voulues]);
  if (cle === cleAnalyse) return;
  cleAnalyse = cle;
  const a = await api("POST", "/analyse", { texte, mode, cases_voulues: voulues });
  if (cle === cleAnalyse) S.analyse = a;
}
async function rafraichir() { await charger(); dessiner(); }

async function naviguer() {
  await toutVider();
  const avant = S.route;
  S.route = lireRoute();
  if (avant.page !== S.route.page || avant.q !== S.route.q || avant.p !== S.route.p) { S.ui.vue = "clip"; }
  if (avant.n !== S.route.n) S.ui.versions = null;
  await charger();
  dessiner();
  if (avant.page !== S.route.page || avant.q !== S.route.q || avant.onglet !== S.route.onglet) $("#page").scrollTo(0, 0);
}

let enCours = false;
async function surveiller() {
  if (enCours) return;
  enCours = true;
  try {
    const e = await api("GET", "/etat");
    if (S.coupe) { S.coupe = false; avis("L'atelier répond de nouveau."); }
    signaler(e.travaux);
    S.travaux = e.travaux;
    if (e.revision !== S.revision) { S.revision = e.revision; await charger(); dessiner(); } else dessinerFile();
  } catch (e) { if (!S.coupe) { S.coupe = true; avis(e.message, true); } }
  enCours = false;
}
/* Prévient à la fin d'une étape, même si l'auteur regarde ailleurs. */
function signaler(travaux) {
  const etats = new Map(travaux.map(t => [t.id, t.etat]));
  if (S.ui.vus) for (const t of travaux) {
    const avant = S.ui.vus.get(t.id);
    if (!avant || avant === t.etat) continue;
    if (t.etat === "echec") avis(`${t.nom}, ${t.ou} : ${t.message}`, true);
    if (t.etat === "fini") avis(`${t.nom}, ${t.ou} : ${t.message}`);
  }
  S.ui.vus = etats;
}
async function voirSysteme(force) { try { S.systeme = await api("GET", "/systeme" + (force ? "?force" : "")); dessinerCote(); } catch { /* signalé par surveiller() */ } }

// ---------- éléments ----------
const ETATS = { ok: "À jour", perime: "À refaire", absent: "À faire", attente: "En attente", encours: "En cours", fini: "Terminé", echec: "Échec", annule: "Annulé", interrompu: "Interrompu" };
const etat = (e, texte) => h`<span class="etat ${e === "fini" ? "ok" : e === "interrompu" ? "perime" : e}">${texte || ETATS[e]}</span>`;
const actifs = (p, q) => S.travaux.filter(t => ["attente", "encours"].includes(t.etat) && t.projet === p && (!q || t.planche === q));

function avancement(x) {
  const total = Math.max(1, x.nb_cases), parts = [x.recit ? 1 : 0, x.scenario === "ok" ? 1 : x.scenario === "perime" ? .5 : 0];
  if (x.mode === "histoire") parts.push(x.images.ok / total);
  return [...parts, x.clips.ok / total, x.film === "ok" ? 1 : 0];
}
const bande = (parts, titre) => h`<div class="bande" role="img" aria-label="${titre}" title="${titre}">${parts.map(v => h`<i style="--part:${Math.round(v * 100)}%"></i>`)}</div>`;

function situation(x) {
  if (actifs(x.projet, x.id).length) return ["encours", "En production"];
  if (!x.recit) return ["absent", "Récit à écrire"];
  if (x.scenario === "absent") return ["absent", "Scénario à créer"];
  if (x.scenario === "perime") return ["perime", "Récit modifié"];
  const im = x.images.absent + x.images.perime, cl = x.clips.absent + x.clips.perime;
  if (x.mode === "histoire" && im) return ["absent", `${pl(im, "image")} à faire`];
  if (cl) return [x.clips.absent ? "absent" : "perime", `${pl(cl, "clip")} à faire`];
  return x.film === "ok" ? ["ok", "Film prêt"] : ["absent", "Film à monter"];
}
const bilan = x => `Récit, scénario, ${x.mode === "histoire" ? "images, " : ""}clips, film : ${situation(x)[1]}`;

// ---------- colonne de gauche ----------
function dessinerCote() {
  const s = S.systeme, r = S.route, liste = S.projet;
  const carte = s?.carte;
  poser($("#cote"), h`
    <a class="marque" href="#/"><svg viewBox="0 0 32 32" aria-hidden="true"><path d="M3 4h13v11H3zM19 4h10v11H19zM3 18h10v10H3z" fill="#fff"/><path d="M16 18h13v10H16z" fill="#f4a91d"/></svg><span>Atelier<small>BD animée</small></span></a>
    <nav>${liste ? h`
      <a href="#/">Tous les projets</a>
      <h2>${liste.nom}</h2>
      <a href="#/p/${liste.id}" ${r.page === "projet" ? brut('aria-current="page"') : ""}>Vue du projet</a>
      ${liste.planches.map((x, i) => h`<a data-cle="c-${x.id}" href="#/p/${liste.id}/${x.id}" ${r.q === x.id ? brut('aria-current="page"') : ""}><span class="rang">${i + 1}</span><span>${x.titre}</span></a>`)}`
      : h`<h2>Projets</h2>${(S.projets || []).map(x => h`<a data-cle="c-${x.id}" href="#/p/${x.id}"><span>${x.nom}</span></a>`)}`}
    </nav>
    <div class="machine">
      <button data-action="machine" title="État de la machine">
        <ul>
          <li><i class="point ${s?.lm ? "" : "non"}"></i>LM Studio${s && !s.lm ? " : arrêté" : ""}</li>
          <li><i class="point ${s?.comfy ? "" : "non"}"></i>ComfyUI${s && !s.comfy ? " : arrêté" : ""}</li>
          ${s && !s.ffmpeg ? h`<li><i class="point non"></i>FFmpeg : absent</li>` : ""}
          ${s?.occupants?.length ? h`<li><i class="point non"></i>${s.occupants[0].nom} occupe la carte</li>` : ""}
        </ul>
        ${carte ? h`<div class="jauge" title="Carte graphique : ${go(carte.utilise)} Go utilisés sur ${go(carte.total)}"><i style="width:${Math.round(carte.utilise / carte.total * 100)}%"></i></div>` : ""}
      </button>
      <div class="themes" role="group" aria-label="Thème">${[["auto", "Auto"], ["clair", "Clair"], ["sombre", "Sombre"]].map(([k, t]) => h`<button data-action="theme" data-v="${k}" aria-pressed="${String((localStorage.theme || "auto") === k)}">${t}</button>`)}</div>
    </div>`);
}

// ---------- accueil ----------
const vueAccueil = () => h`
  <div class="tete"><div><h1>Vos projets</h1></div>
    <div class="actions">${S.projets.length ? h`<button class="bouton principal" data-action="nouveau-projet">Nouveau projet</button>` : ""}</div></div>
  ${S.existant ? h`<div class="note info"><span>Un film de ${pl(S.existant.cases, "case")} fait dans le terminal se trouve dans <b>sortie/</b>. Vous pouvez en faire une copie dans un projet ; l'original ne bouge pas.</span>
    <button class="bouton serre" data-action="reprendre">Le reprendre ici</button></div>` : ""}
  ${S.projets.length ? h`<div class="grille">${S.projets.map(x => {
    const finies = x.planches.filter(p => p.film === "ok").length;
    return h`<article class="carte" data-cle="${x.id}"><div class="vue">${x.couverture ? h`<img src="${x.couverture}" alt="" loading="lazy">` : "Pas encore d'image"}</div>
      <div class="corps"><h2><a href="#/p/${x.id}">${x.nom}</a></h2>
      <p class="doux petit">${pl(x.planches.length, "planche")}${x.duree ? `, ${duree(x.duree)} de film` : ""}</p>
      ${x.planches.length ? bande(x.planches.map(p => { const a = avancement(p); return a.reduce((s, v) => s + v, 0) / a.length; }), `${finies} planche${encore(finies)} sur ${x.planches.length} terminée${encore(finies)}`) : ""}
      </div></article>`; })}</div>`
    : h`<div class="vide"><h2>Commencez votre première histoire</h2>
      <p>Un projet réunit vos planches. Chaque planche part d'un récit ou de vos dessins et devient un film parlant.</p>
      <div class="actions"><button class="bouton principal" data-action="nouveau-projet">Créer un projet</button><button class="bouton" data-action="exemple">Ouvrir un exemple</button></div></div>`}`;

// ---------- projet ----------
function vueProjet() {
  const x = S.projet, o = S.route.onglet, occupe = actifs(x.id).length;
  const onglets = [["planches", "Planches"], ["personnages", "Personnages"], ["style", "Style"], ["film", "Film complet"]];
  return h`
  <div class="tete"><div><p class="fil"><a href="#/">Projets</a></p>
      <input class="titre-edit" aria-label="Nom du projet" data-sauve="projet-nom" value="${x.nom}">
      <input class="resume" aria-label="Description" data-sauve="projet-description" placeholder="Ajouter une description" value="${x.description}"></div>
    <div class="actions"><span id="enregistre" class="doux petit" role="status"></span>
      ${x.planches.length ? h`<button class="bouton" data-action="devis-projet" ${occupe ? brut("disabled") : ""}>${occupe ? "En production…" : "Tout produire…"}</button>` : ""}
      <button class="bouton ${x.planches.length ? "principal" : ""}" data-action="nouvelle-planche">Nouvelle planche</button></div></div>
  <nav class="onglets" aria-label="Projet">${onglets.map(([k, t]) => h`<a href="#/p/${x.id}/${k}" ${o === k ? brut('aria-current="page"') : ""}>${t}</a>`)}</nav>
  ${{ planches: ongletPlanches, personnages: ongletPersonnages, style: ongletStyle, film: ongletFilmProjet }[o]()}`;
}
function ongletPlanches() {
  const x = S.projet;
  if (!x.planches.length) return h`<div class="vide"><h2>Ajoutez une première planche</h2>
    <p>Écrivez un récit, ou déposez un document Word : s'il contient « Planche 1 », « Planche 2 »…, chacune est créée séparément.</p>
    <div class="actions"><button class="bouton principal" data-action="nouvelle-planche">Nouvelle planche</button>
    <label class="bouton">Importer un document<input type="file" accept=".docx,.txt" data-depot="document-projet"></label></div></div>`;
  return h`<div class="grille">${x.planches.map((p, i) => {
    const [e, t] = situation(p);
    return h`<article class="carte" data-cle="${p.id}" draggable="true" data-glisse="planche" data-id="${p.id}"><div class="vue">${p.couverture ? h`<img src="${p.couverture}" alt="" loading="lazy" draggable="false">` : "Pas encore d'image"}</div>
      <div class="corps"><h2><a href="#/p/${x.id}/${p.id}" draggable="false">${i + 1}. ${p.titre}</a></h2>
      <div>${etat(e, t)}</div>${bande(avancement(p), bilan(p))}
      <p class="doux petit">${p.mode === "histoire" ? "À partir d'un récit" : "À partir de vos dessins"}${p.nb_cases ? `, ${pl(p.nb_cases, "case")}, ${duree(p.duree)}` : ""}</p>
      <div class="pied"><button class="bouton leger serre fleche" data-action="ordre-planche" data-id="${p.id}" data-v="-1" aria-label="Avancer ${p.titre}" ${i ? "" : brut("disabled")}>←</button>
      <button class="bouton leger serre fleche" data-action="ordre-planche" data-id="${p.id}" data-v="1" aria-label="Reculer ${p.titre}" ${i < x.planches.length - 1 ? "" : brut("disabled")}>→</button>
      <button class="bouton leger danger serre pousse" data-action="supprimer-planche" data-id="${p.id}">Supprimer</button></div></div></article>`; })}</div>
    <div class="actions" style="margin-top:28px"><label class="bouton">Importer un document<input type="file" accept=".docx,.txt" data-depot="document-projet"></label>
    <button class="bouton leger danger pousse" data-action="supprimer-projet">Supprimer le projet</button></div>`;
}
function ongletPersonnages() {
  const liste = Object.entries(S.projet.personnages);
  return h`<div class="note info"><span>Les personnages trouvés en écrivant un scénario arrivent ici, et gardent la même apparence et la même voix dans les planches suivantes. Une modification s'applique au prochain scénario. Décrivez-les en anglais : les modèles d'image et de vidéo le comprennent mieux.</span>
    <button class="bouton serre" data-action="ajouter-personnage">Ajouter un personnage</button></div>
  ${liste.length ? h`<div class="deux">${liste.map(([nom, f]) => h`<section class="encart pile" data-cle="p-${nom}"><div class="actions"><h2>${nom}</h2><button class="bouton leger danger serre pousse" data-action="oublier-personnage" data-id="${nom}">Retirer</button></div>
    <label class="champ"><span>Apparence</span><textarea data-sauve="perso|${nom}|apparence" placeholder="a tall woman in her forties, short braided hair, wearing a blue wax-print dress">${f.apparence || ""}</textarea><small>Utilisée dans les planches écrites à partir d'un récit.</small></label>
    <label class="champ"><span>Voix</span><textarea data-sauve="perso|${nom}|voix" placeholder="warm, calm voice of a woman in her forties">${f.voix || ""}</textarea></label></section>`)}</div>`
    : h`<div class="vide"><h2>Pas encore de personnage</h2><p>Créez le scénario d'une planche : ses personnages apparaîtront ici.</p></div>`}`;
}
function ongletStyle() {
  const r = S.projet.reglages, d = S.projet.reglages_defaut;
  const champs = [["style_histoire", "Style des images générées", "Pour les planches écrites à partir d'un récit."], ["style_dessins", "Style de vos dessins", "Décrit votre trait, pour que l'animation le respecte."],
    ["teint", "Apparence commune à tous", "Ajoutée à chaque personnage des images générées."], ["voix_narrateur", "Voix du narrateur", "Lit les cartouches et le récit dans tout le projet."]];
  return h`<div class="note info"><span>Ces réglages valent pour tout le projet et s'appliquent au prochain scénario de chaque planche. Écrivez-les en anglais.</span></div>
  <div class="deux">${champs.map(([k, t, aide]) => h`<section class="encart" data-cle="s-${k}"><label class="champ"><span>${t}</span><textarea data-sauve="reglage|${k}">${r[k]}</textarea><small>${aide}</small></label>
    ${r[k] !== d[k] ? h`<button class="bouton leger serre" data-action="reglage-defaut" data-id="${k}">Remettre la valeur de départ</button>` : ""}</section>`)}</div>`;
}
function ongletFilmProjet() {
  const f = S.projet.film, x = S.projet, occupe = actifs(x.id).length;
  if (f.etat === "absent") return h`<div class="vide"><h2>${f.planches ? "Réunissez vos planches" : "Pas encore de film"}</h2>
    <p>${f.planches ? `${pl(f.planches, "planche")} sur ${x.planches.length} ${f.planches > 1 ? "ont" : "a"} un film. Le film complet les met bout à bout, dans l'ordre du projet.` : "Montez d'abord le film d'une planche. Le film complet mettra ensuite toutes les planches bout à bout."}</p>
    <div class="actions">${f.planches ? h`<button class="bouton principal" data-action="film-projet" ${occupe ? brut("disabled") : ""}>Monter le film complet</button>` : ""}</div></div>`;
  return h`<div class="projection pile">${f.etat === "perime" ? h`<div class="note" style="margin:0"><span>Des planches ont changé depuis ce montage.</span><button class="bouton serre" data-action="film-projet" ${occupe ? brut("disabled") : ""}>Remonter le film</button></div>` : ""}
    <video controls preload="metadata" src="${f.url}"></video>
    <div class="actions"><a class="bouton principal" href="${f.url}&telecharger=${encodeURIComponent(x.nom)}.mp4">Télécharger le film</a><span class="doux">${pl(f.planches, "planche")}</span></div></div>`;
}

// ---------- planche ----------
function prochaine(x) {
  const d = Object.fromEntries((x.devis.etapes || []).map(e => [e.etape, e])), temps = e => d[e] ? attente(d[e].secondes) : "";
  const im = x.images.absent + x.images.perime;
  if (!x.recit) return S.route.onglet === "recit" ? null : { t: "Écrire le récit", lien: lienPlanche("recit") };
  if (x.devis.obstacles?.length) return { t: "Déposer les dessins", lien: lienPlanche("dessins") };
  if (x.scenario !== "ok") return { t: x.scenario === "absent" ? "Créer le scénario" : "Réécrire le scénario", etape: "scenario", temps: temps("scenario") };
  if (x.mode === "histoire" && im) return { t: `Créer ${pl(im, "image")}`, etape: "images", temps: temps("images") };
  if (d.videos) return { t: `Créer ${pl(d.videos.nombre, "clip")}`, etape: "videos", temps: temps("videos") };
  if (x.film !== "ok") return { t: "Monter le film", etape: "montage", temps: "" };
  return S.route.onglet === "film" ? null : { t: "Voir le film", lien: lienPlanche("film") };
}
function vuePlanche() {
  const x = S.planche, o = S.route.onglet, occupe = actifs(x.projet, x.id).length || x.active;
  const a = occupe ? null : prochaine(x), faits = (x.dessins || []).filter(d => d.url).length;
  const restent = x.clips.absent + x.clips.perime;
  const onglets = [["recit", "Récit", x.recit ? "" : "À écrire"], ...(x.mode === "dessins" ? [["dessins", "Dessins", x.dessins.length ? `${faits}/${x.dessins.length}` : ""]] : []),
    ["cases", "Cases", x.nb_cases ? `${x.nb_cases - restent}/${x.nb_cases}` : ""], ["film", "Film", x.film === "ok" ? "Prêt" : x.film === "perime" ? "À remonter" : ""]];
  return h`
  <div class="tete"><div><p class="fil"><a href="#/">Projets</a> / <a href="#/p/${x.projet}">${S.projet.nom}</a></p>
      <input class="titre-edit" aria-label="Titre de la planche" data-sauve="planche-titre" value="${x.titre}"></div>
    <div class="actions"><span id="enregistre" class="doux petit" role="status"></span>
      ${occupe ? etat("encours", "En production") : ""}
      ${a?.temps ? h`<span class="doux petit">${a.temps}</span>` : ""}
      ${!occupe && x.devis.etapes.length > 1 ? h`<button class="bouton" data-action="devis-planche">Tout produire…</button>` : ""}
      ${a ? a.lien ? h`<a class="bouton principal" href="${a.lien}">${a.t}</a>` : h`<button class="bouton principal" data-action="etape" data-v="${a.etape}">${a.t}</button>` : ""}</div></div>
  <nav class="onglets" aria-label="Étapes de la planche">${onglets.map(([k, t, s]) => h`<a href="${lienPlanche(k)}" ${o === k ? brut('aria-current="page"') : ""}>${t}${s ? h`<span class="etat">${s}</span>` : ""}</a>`)}</nav>
  ${echecPlanche(x)}
  ${x.scenario === "perime" && !occupe ? h`<div class="note"><span>Le récit a changé depuis le scénario. Réécrivez le scénario, ou gardez-le si la modification n'a pas d'importance.</span><button class="bouton serre" data-action="garder-scenario">Garder ce scénario</button></div>` : ""}
  ${(ONGLETS[o] || ongletRecit)(x)}`;
}
/* Le dernier échec de la planche, tant que rien n'a été relancé. */
function echecPlanche(x) {
  const t = S.travaux.filter(t => t.planche === x.id && !(t.etat === "annule" && t.message.startsWith("Non lancé"))).at(-1);
  if (!t || !["echec", "interrompu"].includes(t.etat)) return "";
  return h`<div class="note erreur"><span><b>${t.nom} : ${ETATS[t.etat].toLowerCase()}.</b> ${t.message}</span>
    ${x.devis.etapes.length ? h`<button class="bouton serre" data-action="devis-planche">Reprendre…</button>` : ""}<button class="bouton serre" data-action="journal" data-id="${t.id}">Voir le détail</button></div>`;
}

const EXEMPLES = {
  histoire: "Ce matin-là, au bord du marigot, la petite Awa trouva une calebasse qui brillait comme le soleil. Elle la prit dans ses mains et l'approcha de son oreille.\n\nLa calebasse murmura : « Donne-moi de l'eau, et je te raconterai le monde. » Awa courut jusqu'au puits, le cœur battant.\n\nLe soir, tout le village était assis sous le baobab. Awa leva la calebasse et dit : « Écoutez, elle a tant d'histoires pour nous ! »\n",
  dessins: "Planche 1 : Le marché\nUn matin de saison sèche, sur la place du village.\n\nPlan 1 : L'arrivée\nOn voit : la place du marché, le matin. Awa porte un panier. Moussa est assis sous un arbre.\nCartouche : Ce matin-là, tout le village s'était réuni.\nAwa : Bonjour, Moussa !\nMoussa : Bonjour, Awa. Assieds-toi.\n\nPlan 2 : Le secret\nOn voit : Awa et Moussa, assis face à face. Awa ouvre son panier.\nAwa : Regarde ce que j'ai trouvé au bord du marigot.\nCartouche : Dans le panier, une calebasse brillait comme le soleil.\n" };

function ongletRecit(x) {
  const histoire = x.mode === "histoire", a = S.analyse || {};
  return h`<div class="recit"><div>
    <div class="outils"><label class="bouton serre">Importer un document<input type="file" accept=".docx,.txt" data-depot="document"></label>
      ${histoire ? h`<label class="actions petit">Nombre de cases <select class="champ-nu" style="width:auto" data-sauve="planche-cases"><option value="auto" ${x.cases_voulues === "auto" ? brut("selected") : ""}>automatique</option>${Array.from({ length: 60 }, (_, i) => h`<option ${x.cases_voulues === String(i + 1) ? brut("selected") : ""}>${i + 1}</option>`)}</select></label>`
      : h`<button class="bouton serre" data-action="inserer-plan">Ajouter un plan</button>`}
      ${x.texte.trim() ? "" : h`<button class="bouton leger serre" data-action="texte-exemple">Mettre un exemple</button>`}</div>
    <textarea class="page-texte" id="recit" data-sauve="recit" aria-label="Récit de la planche" spellcheck="true" lang="fr" placeholder="${histoire ? "Écrivez ou collez votre histoire. Mettez les paroles entre guillemets : « … »" : "Plan 1 : titre du plan\nOn voit : le décor, les personnages et leur place\nCartouche : ce que dit le narrateur\nAwa : ce que dit Awa"}">${x.texte}</textarea></div>
    <aside class="encart lecture" id="lecture">${lecture(a, histoire)}</aside></div>`;
}
function lecture(a, histoire) {
  if (a.vide) return h`<h2>Ce que l'atelier comprend</h2><p class="doux" style="margin-top:8px">${a.alertes?.[0] || "Écrivez : le nombre de cases et la durée du film apparaîtront ici, au fur et à mesure."}</p>`;
  return h`<h2>Ce que l'atelier comprend</h2>
    <div class="chiffres">${!histoire && a.plans ? h`<span><b>${a.plans.length}</b>plan${encore(a.plans.length)}</span>` : ""}<span><b>${a.clips}</b>${histoire ? "case" : "clip"}${encore(a.clips)}</span><span><b>${duree(a.duree)}</b>de film</span></div>
    ${a.alertes?.length ? h`<ul class="alertes">${a.alertes.map(t => h`<li>${t}</li>`)}</ul>` : ""}
    ${a.voix?.length ? h`<h3>Qui parle</h3><ul class="liste-lue" style="margin-bottom:14px">${a.voix.map(v => h`<li>${v.nom} <span>${pl(v.mots, "mot")}</span></li>`)}</ul>` : ""}
    ${a.ecartees?.length ? h`<details><summary>${pl(a.ecartees.length, "note")} de travail non racontée${encore(a.ecartees.length)}</summary><ul class="liste-lue">${a.ecartees.map(t => h`<li>${t}</li>`)}</ul></details>` : ""}
    ${histoire ? h`<h3>Découpage</h3><ul class="liste-lue">${(a.cases || []).map((t, i) => h`<li><b>${i + 1}</b> ${t}</li>`)}</ul>`
      : h`<h3>Plans</h3><ul class="liste-lue">${(a.plans || []).map(p => h`<li>${p.titre} <span>${pl(p.clips, "clip")}, ${duree(p.duree)}</span></li>`)}</ul>`}`;
}

function ongletDessins(x) {
  if (!x.dessins.length) return h`<div class="vide"><h2>Écrivez d'abord les plans</h2><p>Chaque titre « Plan 1 », « Plan 2 »… du récit crée ici un emplacement pour son dessin.</p><div class="actions"><a class="bouton" href="${lienPlanche("recit")}">Aller au récit</a></div></div>`;
  const manque = x.dessins.filter(d => !d.url).length;
  return h`<div data-zone="dessins"><div class="outils"><label class="bouton ${manque ? "principal" : ""}">Déposer plusieurs dessins<input type="file" multiple accept=".png,.jpg,.jpeg,.webp" data-depot="dessins"></label>
    <span class="doux petit">Un fichier nommé « plan_3.png » va au plan 3 ; les autres remplissent les places libres dans l'ordre. Vous pouvez aussi glisser les fichiers ici.</span></div>
  <div class="grille">${x.dessins.map(d => h`<article class="emplacement" data-cle="d-${d.n}" data-emplacement="${d.n}">
    <div class="vue">${d.url ? h`<img src="${d.vignette}" alt="Dessin du plan ${d.n}" draggable="true" data-glisse="dessin" data-id="${d.n}">` : h`<label>Déposer le dessin<input type="file" accept=".png,.jpg,.jpeg,.webp" data-depot="dessin" data-n="${d.n}"></label>`}</div>
    <div class="corps"><h3>${d.titre || `Plan ${d.n}, absent du récit`}</h3>
    ${d.recadre ? h`<p class="petit"><span class="etat perime">Sera recadré</span> <span class="doux">${d.taille[0]} x ${d.taille[1]} : les bords seront coupés, car le film est en 16:9.</span></p>` : ""}
    ${d.url ? h`<div class="actions"><label class="bouton serre">Remplacer<input type="file" accept=".png,.jpg,.jpeg,.webp" data-depot="dessin" data-n="${d.n}"></label><button class="bouton leger danger serre" data-action="retirer-dessin" data-n="${d.n}">Retirer</button></div>` : ""}</div></article>`)}</div></div>`;
}

function etatCase(x, c) {
  if (x.mode === "histoire" && c.image.etat !== "ok") return c.image.etat === "absent" ? ["absent", "Image à faire"] : ["perime", "Image à refaire"];
  if (c.clip.etat === "absent") return ["absent", c.image.url ? "Clip à faire" : "Dessin manquant"];
  return c.clip.etat === "perime" ? ["perime", "Clip à refaire"] : null;
}
const parole = r => r.narrateur ? h`<p class="cartouche">${r.texte}</p>` : h`<p class="bulle"><b>${r.qui}</b>${r.texte}</p>`;
function caseEnCours(x) {
  const t = S.travaux.find(t => t.etat === "encours" && t.planche === x.id && ["images", "videos"].includes(t.etape));
  return t ? +(t.message.match(/^Case (\d+)$/)?.[1] || 0) : 0;
}
function ongletCases(x) {
  if (!x.nb_cases) {
    const t = actifs(x.projet, x.id).find(t => t.etape === "scenario");
    return h`<div class="vide"><h2>${t ? "Le scénario s'écrit" : "Pas encore de cases"}</h2><p>${t ? "Les cases apparaîtront ici dès qu'il sera terminé. Vous pouvez suivre l'avancement en bas de l'écran." : x.recit ? "Créez le scénario : le récit sera découpé en cases, que vous pourrez relire et corriger avant de produire les images et les clips." : "Écrivez d'abord le récit de la planche."}</p></div>`;
  }
  const n = S.route.n, c = x.cases.find(c => c.n === n), produit = caseEnCours(x);
  return h`<div class="atelier ${c ? "ouvert" : ""}"><div class="planche">${x.cases.map(k => {
    const e = etatCase(x, k);
    return h`<article class="case ${k.suite ? "suite" : ""} ${k.n === n ? "choisie" : ""} ${k.n === produit ? "encours" : ""}" data-cle="k-${k.n}" ${k.suite ? brut('title="Enchaîne avec la case précédente"') : ""}>
      <span class="num">${k.n}</span><div class="vue">${k.image.vignette ? h`<img src="${k.image.vignette}" alt="" loading="lazy">` : "Image à créer"}${k.n === produit ? etat("encours", "En cours") : e ? etat(...e) : ""}</div>
      <div class="dit">${k.dialogue.length ? k.dialogue.map(parole) : h`<p class="doux petit">Personne ne parle.</p>`}</div>
      <a class="ouvre" href="${lienPlanche("cases", k.n)}" aria-label="Ouvrir la case ${k.n}"></a></article>`; })}</div>
    ${c ? fiche(x, c) : ""}</div>`;
}
const MISE_EN_SCENE = [["Action", "Action"], ["Scene", "Décor"], ["Characters", "Personnages à l'image"], ["Camera", "Caméra"], ["Audio", "Sons"]];
function fiche(x, c) {
  const occupe = actifs(x.projet, x.id).length, off = occupe ? brut("disabled") : "", vue = S.ui.vue === "clip" && !c.clip.url ? "image" : S.ui.vue;
  const cible = c[vue], quoi = vue === "clip" ? "clip" : "image", dessin = x.mode === "dessins", k = `${c.n}`;
  const peutImage = !dessin && vue === "image";
  return h`<aside class="fiche" data-cle="fiche-${c.n}" aria-label="Case ${c.n}"><header><h2>Case ${c.n}</h2>
      <a class="bouton leger serre fleche" aria-label="Case précédente" href="${lienPlanche("cases", Math.max(1, c.n - 1))}">←</a><a class="bouton leger serre fleche" aria-label="Case suivante" href="${lienPlanche("cases", Math.min(x.nb_cases, c.n + 1))}">→</a>
      <a class="bouton leger serre" href="${lienPlanche("cases")}">Fermer</a></header>
    <div class="contenu">
      <div class="ecran">${vue === "clip" ? h`<video data-cle="v" controls preload="metadata" src="${c.clip.url}" ${c.image.vignette ? h`poster="${c.image.vignette}"` : ""}></video>` : c.image.url ? h`<img data-cle="i" src="${c.image.url}" alt="Image de la case ${c.n}">` : "Pas encore d'image"}</div>
      <div class="actions"><div class="bascule" role="group" aria-label="Afficher"><button data-action="vue" data-v="clip" aria-pressed="${String(vue === "clip")}" ${c.clip.url ? "" : brut("disabled")}>Clip</button><button data-action="vue" data-v="image" aria-pressed="${String(vue === "image")}">Image</button></div>
        ${cible.etat !== "ok" || !c.clip.url ? etat(cible.etat) : ""}
        ${peutImage ? h`<button class="bouton serre pousse" data-action="refaire" data-v="images" ${off}>${c.image.url ? "Refaire l'image" : "Créer l'image"}</button><label class="bouton serre">Mettre la mienne<input type="file" accept=".png,.jpg,.jpeg,.webp" data-depot="image-case" ${off}></label>`
      : c.image.url ? h`<button class="bouton serre pousse" data-action="refaire" data-v="videos" ${off}>${c.clip.url ? "Refaire le clip" : "Créer le clip"}</button>` : ""}
      </div>
      ${cible.etat === "perime" ? h`<div class="note" style="margin:0"><span>${quoi === "clip" ? "Le texte, la durée ou l'image de départ a changé depuis ce clip." : "La description a changé depuis cette image."}</span><button class="bouton serre" data-action="garder" data-v="${quoi}" ${off}>C'est bon comme ça</button></div>` : ""}
      ${S.ui.versions?.length ? h`<details open><summary>Versions précédentes (${S.ui.versions.length})</summary><div class="versions">${S.ui.versions.map(v => h`<figure data-cle="${v.nom}">${quoi === "clip" ? h`<video controls preload="metadata" src="${v.url}"></video>` : h`<img src="${v.url}" alt="" loading="lazy">`}<figcaption>${quand(v.date)}<button class="bouton serre" data-action="remettre" data-v="${quoi}" data-id="${v.nom}" ${off}>Remettre celle-ci</button></figcaption></figure>`)}</div></details>` : ""}
      <section class="pile"><h3>Ce qu'on entend</h3>${c.paroles.length ? c.paroles.map((r, i) => h`<label class="champ" data-cle="r-${c.n}-${i}"><span>${c.dialogue[i]?.qui || r.qui}${r.langue !== "français" ? h` <em class="doux petit">${r.langue}</em>` : ""}</span><textarea lang="fr" data-sauve="case|${k}|parole|${i}">${r.texte}</textarea></label>`) : h`<p class="doux">Personne ne parle dans cette case.</p>`}
        <label class="champ"><span>Durée du clip <output>${c.duree} s</output></span><input type="range" min="4" max="10" step="1" value="${c.duree}" data-sauve="case|${k}|duree">
        ${c.duree_conseillee && c.duree_conseillee > c.duree ? h`<small class="etat perime" style="display:inline-block">Ce texte demande environ ${c.duree_conseillee} s : il risque d'être coupé.</small>` : ""}</label></section>
      ${dessin ? "" : h`<details><summary>Description de l'image</summary><label class="champ"><textarea aria-label="Description de l'image" data-sauve="case|${k}|image">${c.image_prompt}</textarea><small>En anglais, pour le modèle d'image.</small></label></details>`}
      ${c.sections ? h`<details><summary>Mise en scène du clip</summary><div class="pile">${MISE_EN_SCENE.filter(([s]) => c.sections[s] !== undefined).map(([s, t]) => h`<label class="champ"><span>${t}</span><textarea data-sauve="case|${k}|section|${s}">${c.sections[s]}</textarea></label>`)}<p class="doux petit">En anglais, pour le modèle vidéo. « From 0 to 3 seconds » indique le moment de chaque geste.</p></div></details>`
      : h`<details><summary>Texte envoyé au modèle vidéo</summary><label class="champ"><textarea aria-label="Texte du clip" data-sauve="case|${k}|video">${c.video_brut}</textarea></label></details>`}
      <div class="actions"><button class="bouton leger serre" data-action="deplacer-case" data-v="-1" ${c.n > 1 && !occupe ? "" : brut("disabled")}>Avancer</button><button class="bouton leger serre" data-action="deplacer-case" data-v="1" ${c.n < x.nb_cases && !occupe ? "" : brut("disabled")}>Reculer</button>
        <button class="bouton leger danger serre pousse" data-action="supprimer-case" ${x.nb_cases > 1 && !occupe ? "" : brut("disabled")}>Supprimer la case</button></div>
    </div></aside>`;
}

function ongletFilm(x) {
  if (!x.film_url) {
    const reste = x.clips.absent;
    return h`<div class="vide"><h2>Pas encore de film</h2><p>${x.nb_cases ? reste ? `Il reste ${pl(reste, "clip")} à créer avant le montage.` : "Tous les clips sont là : montez le film." : "Le film se monte quand toutes les cases ont leur clip."}</p></div>`;
  }
  let t = 0;
  const occupe = actifs(x.projet, x.id).length;
  return h`<div class="projection pile">${x.film === "perime" && !occupe ? h`<div class="note" style="margin:0"><span>Des clips ont changé depuis ce montage.</span>${x.clips.absent ? "" : h`<button class="bouton serre" data-action="etape" data-v="montage">Remonter avec les clips actuels</button>`}</div>` : ""}
    <div><video id="film" controls preload="metadata" src="${x.film_url}"></video>
    <div class="chapitres" aria-label="Aller à une case">${x.film === "ok" ? x.cases.map(c => { const d = t; t += c.clip.duree || c.duree; return h`<button data-action="chapitre" data-v="${d.toFixed(2)}" data-cle="h-${c.n}"><img src="${c.image.vignette}" alt="" loading="lazy">Case ${c.n}</button>`; }) : ""}</div></div>
    <div class="actions"><a class="bouton" href="${x.film_url}&telecharger=${encodeURIComponent(`${S.projet.nom} - ${x.titre}`)}.mp4">Télécharger le film</a><span class="doux">${duree(x.duree)}, ${pl(x.nb_cases, "case")}</span></div></div>`;
}
const ONGLETS = { recit: ongletRecit, dessins: x => x.dessins ? ongletDessins(x) : ongletRecit(x), cases: ongletCases, film: ongletFilm };

// ---------- production ----------
function dessinerFile() {
  const t = S.travaux.find(t => t.etat === "encours"), suivants = S.travaux.filter(t => t.etat === "attente"), reste = [t, ...suivants].filter(Boolean).reduce((s, x) => s + (x.reste || 0), 0);
  document.title = t ? `${Math.round((t.part || 0) * 100)} % ${t.nom} · Atelier` : "Atelier BD animée";
  if (!S.travaux.length) return poser($("#file"), "");
  const visibles = [...S.travaux].reverse(), dernier = visibles[0];
  poser($("#file"), h`<div class="barre">${t ? h`<div class="quoi"><b>${t.nom}</b>, ${t.ou}<br><span class="doux petit">${t.message || "Démarrage…"}${t.total > 1 ? `, ${t.fait} terminé${encore(t.fait)} sur ${t.total}` : ""}</span></div>
      <div class="avance">${bande([t.part || 0], `${Math.round((t.part || 0) * 100)} %`)}</div>
      <span class="petit">Reste ${attente(reste)}${suivants.length ? ` pour ${pl(suivants.length + 1, "étape")}` : ""}</span>
      <button class="bouton serre" data-action="annuler" data-id="${t.id}">Arrêter</button>`
    : h`<div class="quoi"><span class="doux">Dernière production :</span> ${dernier.nom}, ${dernier.ou}</div>${etat(dernier.etat)}<span class="pousse"></span>`}
    <button class="bouton leger serre" data-action="file" aria-expanded="${String(S.ui.file)}">${S.ui.file ? "Masquer" : "Détails"}</button></div>
  ${S.ui.file ? h`<ul class="travaux">${visibles.map(x => h`<li data-cle="t-${x.id}">${etat(x.etat)}<div><b>${x.nom}</b>, ${x.ou} <span class="doux petit">${x.projet_nom}</span><br><span class="petit">${x.message}${x.fin && x.debut ? h` <span class="doux">${duree(x.fin - x.debut)}</span>` : ""}</span></div>
      <div class="actions">${x.debut ? h`<button class="bouton leger serre" data-action="journal" data-id="${x.id}">${S.ui.journal?.id === x.id ? "Fermer le journal" : "Journal"}</button>` : ""}${["attente", "encours"].includes(x.etat) ? h`<button class="bouton leger serre" data-action="annuler" data-id="${x.id}">Annuler</button>` : ""}</div>
      ${S.ui.journal?.id === x.id ? h`<pre>${S.ui.journal.lignes.join("\n") || "Rien à afficher."}</pre>` : ""}</li>`)}
      <li style="border:0"><span></span><span></span><button class="bouton leger serre" data-action="nettoyer">Effacer l'historique</button></li></ul>` : ""}`);
}

// ---------- dessin de la page ----------
function dessiner() {
  const page = $("#page"), r = S.route;
  // les données de la nouvelle page arrivent : on garde l'écran actuel jusque-là
  const pret = r.page === "accueil" ? S.projets : r.page === "projet" ? S.projet?.id === r.p : S.planche?.id === r.q && r.onglet;
  if (!S.probleme && !pret) return;
  if (S.probleme) poser(page, h`<div class="vide" data-cle="probleme"><h2>${S.probleme}</h2><p></p><div class="actions"><a class="bouton" href="#/">Voir tous les projets</a></div></div>`);
  else poser(page, h`<div data-cle="${S.route.page}-${S.route.p || ""}-${S.route.q || ""}-${S.route.onglet || ""}">${{ accueil: vueAccueil, projet: vueProjet, planche: vuePlanche }[S.route.page]()}</div>`);
  dessinerCote();
  dessinerFile();
}

// ---------- dialogues ----------
/* Renvoie les valeurs du formulaire, ou null si l'auteur renonce. */
function demander(contenu) {
  const d = $("#dialogue");
  d.innerHTML = rendu(h`<form method="dialog">${contenu}</form>`);
  d.showModal();
  return new Promise(fin => d.addEventListener("close", () => fin(d.returnValue === "oui" ? Object.fromEntries(new FormData($("form", d))) : null), { once: true }));
}
const boutons = (oui, classe = "principal") => h`<div class="actions"><button class="bouton" value="non" formnovalidate>Annuler</button><button class="bouton ${classe}" value="oui">${oui}</button></div>`;
const confirmer = (titre, texte, oui, classe) => demander(h`<h2>${titre}</h2><p>${texte}</p>${boutons(oui, classe)}`);
$("#dialogue").addEventListener("click", e => { if (e.target === e.currentTarget) e.currentTarget.close("non"); });
/* Entrée valide le bouton principal, pas « Annuler ». */
$("#dialogue").addEventListener("keydown", e => {
  if (e.key === "Enter" && e.target.nodeName === "INPUT") { e.preventDefault(); $('button[value="oui"]', e.currentTarget)?.click(); }
});

async function devis(chemin, titre) {
  const d = await api("GET", `${chemin}/devis`);
  const remplace = S.planche?.scenario === "perime" && S.planche.clips.absent < S.planche.nb_cases;
  if (!d.etapes.length) {
    await demander(h`<h2>${d.obstacles.length ? "Il manque quelque chose" : "Tout est à jour"}</h2>${d.obstacles.length ? h`<ul class="alertes">${d.obstacles.map(o => h`<li>${o}</li>`)}</ul>` : h`<p>Il n'y a rien à produire.</p>`}<div class="actions"><button class="bouton principal" value="non">Fermer</button></div>`);
    return;
  }
  const s = S.systeme, arrets = [d.etapes.some(e => e.etape === "scenario") && s && !s.lm && "LM Studio est arrêté.", d.etapes.some(e => ["images", "videos"].includes(e.etape)) && s && !s.comfy && "ComfyUI est arrêté."].filter(Boolean);
  const ok = await demander(h`<h2>${titre}</h2><p>Les étapes s'enchaînent seules. Vous pouvez continuer à écrire, ou laisser l'ordinateur travailler.</p>
    <ul class="devis">${d.etapes.map(e => h`<li><span>${e.nom}${e.nombre > 1 ? h` <span class="doux">${pl(e.nombre, "case")}</span>` : ""}</span><span>${attente(e.secondes)}</span></li>`)}<li><b>Total estimé</b><b>${attente(d.secondes)}</b></li></ul>
    ${remplace ? h`<p class="petit">Le scénario sera réécrit. Les images et les clips actuels seront rangés dans les versions du dossier de la planche.</p>` : ""}
    ${arrets.length || d.obstacles.length ? h`<ul class="alertes">${arrets.map(o => h`<li>${o} Démarrez-le avant de lancer.</li>`)}${d.obstacles.map(o => h`<li>${o} Cette planche sera laissée de côté.</li>`)}</ul>` : ""}
    ${boutons("Lancer la production")}`);
  if (ok) { await api("POST", `${chemin}/produire`, { etape: "tout" }); await surveiller(); }
}

// ---------- actions ----------
const caseOuverte = () => S.planche.cases.find(c => c.n === S.route.n);
const ACTIONS = {
  async "nouveau-projet"() {
    const r = await demander(h`<h2>Nouveau projet</h2><label class="champ"><span>Nom</span><input name="nom" required maxlength="80" autofocus placeholder="La vie de Thomas Sankara"></label><label class="champ"><span>Description (facultatif)</span><input name="description" maxlength="400"></label>${boutons("Créer le projet")}`);
    if (r) location.hash = `#/p/${(await api("POST", "/projets", r)).id}`;
  },
  async exemple() {
    const { id } = await api("POST", "/projets", { nom: "La calebasse d'Awa", description: "Un exemple court pour découvrir l'atelier" });
    const q = await api("POST", `/projets/${id}/planches`, { titre: "La calebasse qui parle", mode: "histoire", recit: EXEMPLES.histoire });
    location.hash = `#/p/${id}/${q.id}/recit`;
  },
  async reprendre() {
    const r = await demander(h`<h2>Reprendre le travail du terminal</h2><p>Le scénario, les images, les clips et le film sont copiés dans un nouveau projet. Le récit est reconstitué à partir du texte des cases.</p><label class="champ"><span>Nom du projet</span><input name="nom" required maxlength="80" value="Mon travail" autofocus></label>${boutons("Copier dans un projet")}`);
    if (!r) return;
    avis("Copie en cours…");
    const { projet, planche } = await api("POST", "/reprendre", r);
    location.hash = `#/p/${projet}/${planche}`;
  },
  async "nouvelle-planche"() {
    const r = await demander(h`<h2>Nouvelle planche</h2><label class="champ"><span>Titre</span><input name="titre" required maxlength="120" autofocus placeholder="La naissance"></label>
      <fieldset class="choix"><legend>Point de départ</legend><label><input type="radio" name="mode" value="histoire" checked><b>Un récit</b><span class="petit doux">Vous écrivez l'histoire, l'atelier crée les images.</span></label>
      <label><input type="radio" name="mode" value="dessins"><b>Mes dessins</b><span class="petit doux">Vous décrivez les plans et déposez vos images.</span></label></fieldset>${boutons("Créer la planche")}`);
    if (r) location.hash = `#/p/${S.projet.id}/${(await api("POST", `/projets/${S.projet.id}/planches`, r)).id}/recit`;
  },
  async "supprimer-projet"() {
    if (await confirmer("Supprimer ce projet ?", `« ${S.projet.nom} » et ses ${pl(S.projet.planches.length, "planche")} iront dans le dossier projets/.corbeille, d'où vous pourrez les récupérer.`, "Supprimer", "danger")) { await api("DELETE", `/projets/${S.projet.id}`); location.hash = "#/"; }
  },
  async "supprimer-planche"(b) {
    const x = S.projet.planches.find(p => p.id === b.dataset.id);
    if (await confirmer("Supprimer cette planche ?", `« ${x.titre} » ira dans le dossier projets/.corbeille, avec ses images et ses clips.`, "Supprimer", "danger")) await api("DELETE", `/projets/${S.projet.id}/planches/${x.id}`);
  },
  async "ordre-planche"(b) {
    const o = S.projet.planches.map(p => p.id), i = o.indexOf(b.dataset.id), j = i + +b.dataset.v;
    [o[i], o[j]] = [o[j], o[i]];
    await api("PATCH", `/projets/${S.projet.id}`, { ordre: o });
  },
  async "ajouter-personnage"() {
    const r = await demander(h`<h2>Nouveau personnage</h2><label class="champ"><span>Nom, comme dans le récit</span><input name="nom" required maxlength="60" autofocus></label><label class="champ"><span>Apparence, en anglais</span><textarea name="apparence" placeholder="a tall woman in her forties, short braided hair, wearing a blue wax-print dress"></textarea></label><label class="champ"><span>Voix, en anglais</span><textarea name="voix" placeholder="warm, calm voice of a woman in her forties"></textarea></label>${boutons("Ajouter")}`);
    if (r) await api("PATCH", `/projets/${S.projet.id}`, { personnages: { ...S.projet.personnages, [r.nom]: { apparence: r.apparence, voix: r.voix } } });
  },
  async "oublier-personnage"(b) {
    const p = { ...S.projet.personnages };
    delete p[b.dataset.id];
    if (await confirmer(`Retirer ${b.dataset.id} ?`, "Son apparence et sa voix seront réinventées au prochain scénario où il apparaît.", "Retirer", "danger")) await api("PATCH", `/projets/${S.projet.id}`, { personnages: p });
  },
  "reglage-defaut": b => api("PATCH", `/projets/${S.projet.id}`, { reglages: { [b.dataset.id]: "" } }),
  "devis-projet": () => devis(`/projets/${S.projet.id}`, "Produire tout le projet"),
  "devis-planche": () => devis(base(), "Produire toute la planche"),
  "film-projet": () => api("POST", `/projets/${S.projet.id}/produire`, { etape: "film_projet" }),
  async etape(b) {
    const x = S.planche, e = b.dataset.v;
    if (e === "scenario" && x.nb_cases && !await confirmer("Réécrire le scénario ?", "Les cases seront recréées. Vos corrections, images et clips actuels seront rangés dans les versions du dossier de la planche.", "Réécrire")) return;
    await api("POST", `${base()}/produire`, { etape: e });
    if (e === "scenario") location.hash = lienPlanche("cases");
  },
  "garder-scenario": () => api("POST", `${base()}/garder/scenario`, {}),
  refaire: b => api("POST", `${base()}/produire`, { etape: b.dataset.v, cible: [S.route.n] }),
  garder: b => api("POST", `${base()}/garder/${b.dataset.v}/${S.route.n}`, {}),
  remettre: b => api("POST", `${base()}/versions/${b.dataset.v}/${S.route.n}`, { nom: b.dataset.id }),
  async vue(b) { S.ui.vue = b.dataset.v; await chargerVersions(); dessiner(); },
  async "deplacer-case"(b) {
    const o = S.planche.cases.map(c => c.n), i = S.route.n - 1, j = i + +b.dataset.v;
    [o[i], o[j]] = [o[j], o[i]];
    await api("POST", `${base()}/cases/ordre`, { ordre: o });
    location.hash = lienPlanche("cases", j + 1);
  },
  async "supprimer-case"() {
    const n = S.route.n;
    if (!await confirmer(`Supprimer la case ${n} ?`, "Son texte ne sera plus dit dans le film. Son image et son clip iront dans la corbeille.", "Supprimer", "danger")) return;
    await api("POST", `${base()}/cases/ordre`, { ordre: S.planche.cases.map(c => c.n).filter(x => x !== n) });
    location.hash = lienPlanche("cases");
  },
  "retirer-dessin": b => api("DELETE", `${base()}/dessins/${b.dataset.n}`),
  "texte-exemple"() { ecrireRecit(EXEMPLES[S.planche.mode]); },
  "inserer-plan"() {
    const t = $("#recit"), n = Math.max(0, ...[...t.value.matchAll(/^\s*plan\s*n?°?\s*0*(\d+)/gim)].map(m => +m[1])) + 1;
    ecrireRecit(`${t.value.trimEnd()}${t.value.trim() ? "\n\n" : ""}Plan ${n} : \nOn voit : \nCartouche : \n`);
    const fin = t.value.lastIndexOf(`Plan ${n} : `) + `Plan ${n} : `.length;
    t.focus(); t.setSelectionRange(fin, fin);
  },
  chapitre(b) { const v = $("#film"); v.currentTime = +b.dataset.v + .05; v.play(); },
  file() { S.ui.file = !S.ui.file; S.ui.journal = null; dessinerFile(); },
  async journal(b) {
    const id = +b.dataset.id;
    S.ui.journal = S.ui.journal?.id === id && S.ui.file ? null : { id, lignes: (await api("GET", `/travaux/${id}/journal`)).lignes };
    S.ui.file = true;
    dessinerFile();
  },
  annuler: b => api("POST", `/travaux/${b.dataset.id}/annuler`, {}),
  nettoyer: () => api("POST", "/travaux/nettoyer", {}),
  theme(b) { localStorage.theme = b.dataset.v; theme(); dessinerCote(); },
  async machine() {
    await voirSysteme(true);
    const s = S.systeme, ligne = (ok, nom, oui, non) => h`<li><span><b>${nom}</b><br><span class="petit doux">${ok ? oui : non}</span></span>${ok ? etat("ok", "Prêt") : etat("echec", "Arrêté")}</li>`;
    await demander(h`<h2>État de la machine</h2><ul class="devis">
      ${ligne(s.lm, "LM Studio", `Écrit les scénarios${s.modele ? ` avec ${s.modele}` : ""}.`, "Ouvrez LM Studio, puis Developer > Local API server.")}
      ${ligne(s.comfy, "ComfyUI", "Crée les images et les clips.", "Démarrez ComfyUI dans un terminal : python main.py, depuis son dossier.")}
      ${ligne(s.ffmpeg, "FFmpeg", "Monte les films.", "Installez-le : sudo apt install ffmpeg")}
      ${s.carte ? h`<li><span><b>${s.carte.nom}</b><br><span class="petit doux">${go(s.carte.utilise)} Go utilisés sur ${go(s.carte.total)}</span></span></li>` : ""}</ul>
      ${s.occupants.length ? h`<ul class="alertes">${s.occupants.map(o => h`<li>${o.nom} occupe ${go(o.mio)} Go de la carte graphique. Fermez-le avant de créer des clips.</li>`)}</ul>` : ""}
      <div class="actions"><button class="bouton principal" value="non">Fermer</button></div>`);
  },
};
function ecrireRecit(texte) {
  const t = $("#recit");
  t.value = texte;
  t.dispatchEvent(new Event("input", { bubbles: true }));
}

document.addEventListener("click", async e => {
  const b = e.target.closest("[data-action]");
  if (!b || b.disabled) return;
  b.disabled = b.nodeName === "BUTTON";
  try {
    await toutVider();
    await ACTIONS[b.dataset.action](b);
    await surveiller();
  } catch (x) { avis(x.message, true); }
  b.disabled = false;
  if (b.isConnected) dessiner();
});

/* Chaque champ dit ce qu'il enregistre dans data-sauve. */
let minuteurLecture;
document.addEventListener("input", e => {
  const el = e.target, cle = el.dataset.sauve;
  if (!cle) return;
  const v = el.value, [genre, ...r] = cle.split("|"), p = S.route.p, ici = p && S.route.q && base();
  const patch = (chemin, corps, delai) => plusTard(cle, k => api("PATCH", chemin, corps, { keepalive: k }), delai);
  if (genre === "projet-nom" || genre === "planche-titre") { if (v.trim()) patch(genre === "projet-nom" ? `/projets/${p}` : ici, { [genre === "projet-nom" ? "nom" : "titre"]: v }); }
  else if (genre === "projet-description") patch(`/projets/${p}`, { description: v });
  else if (genre === "reglage") patch(`/projets/${p}`, { reglages: { [r[0]]: v } }, 1200);
  else if (genre === "perso") {
    S.projet.personnages[r[0]] = { ...S.projet.personnages[r[0]], [r[1]]: v };
    patch(`/projets/${p}`, { personnages: S.projet.personnages }, 1000);
  } else if (genre === "planche-cases") { patch(ici, { cases_voulues: v }, 0); }
  else if (genre === "recit") {
    S.planche.texte = v;
    patch(ici, { recit: v });
    clearTimeout(minuteurLecture);
    minuteurLecture = setTimeout(async () => {
      try { await analyser(v, S.planche.mode, S.planche.cases_voulues); const l = $("#lecture"); if (l) poser(l, lecture(S.analyse, S.planche.mode === "histoire")); } catch { /* signalé par surveiller() */ }
    }, 250);
  } else if (genre === "case") {
    const [n, quoi, x] = r, chemin = `${ici}/cases/${n}`;
    if (quoi === "duree") { $("output", el.closest("label")).textContent = `${v} s`; patch(chemin, { duree: +v }); }
    else if (quoi === "image" || quoi === "video") patch(chemin, { [quoi]: v }, 1000);
    else if (quoi === "section") patch(chemin, { sections: { [x]: v } }, 1000);
    else if (quoi === "parole") {
      // les répliques partent ensemble : une seule clé pour toute la case
      const textes = [...document.querySelectorAll(`[data-sauve^="case|${n}|parole|"]`)].map(t => t.value);
      if (textes.every(t => t.trim())) patch(chemin, { paroles: textes }, 1000);
    }
  }
});
document.addEventListener("focusout", e => { if (saisies.has(e.target.dataset?.sauve)) vider(e.target.dataset.sauve); });

// ---------- dépôts de fichiers ----------
const envoyer = (chemin, f) => api("PUT", `${chemin}?nom=${encodeURIComponent(f.name)}`, f);
async function deposerDessins(fichiers) {
  const images = [...fichiers].filter(f => /\.(png|jpe?g|webp)$/i.test(f.name)).sort((a, b) => a.name.localeCompare(b.name, "fr", { numeric: true }));
  if (!images.length) throw new Error("Déposez des images PNG, JPG ou WebP.");
  const places = S.planche.dessins, connus = new Set(places.map(d => d.n)), pris = new Set(), reste = [], plan = [];
  for (const f of images) {
    const n = +(f.name.match(/(\d+)(?=\D*$)/)?.[1] || 0);
    if (connus.has(n) && !pris.has(n)) { pris.add(n); plan.push([n, f]); } else reste.push(f);
  }
  const libres = places.filter(d => !d.url && !pris.has(d.n)).map(d => d.n);
  let trop = 0;
  for (const f of reste) { const n = libres.shift(); if (n) plan.push([n, f]); else trop++; }
  for (const [n, f] of plan) await envoyer(`${base()}/dessins/${n}`, f);
  avis(`${pl(plan.length, "dessin")} en place.`);
  if (trop) avis(`${pl(trop, "image")} en trop : aucun plan libre. Ajoutez les plans dans le récit.`, true);
}
const DEPOTS = {
  async "document-projet"(f) {
    const { planches } = await envoyer(`/projets/${S.projet.id}/document`, f[0]);
    avis(`${pl(planches.length, "planche")} créée${encore(planches.length)}.`);
    if (planches.length === 1) location.hash = `#/p/${S.projet.id}/${planches[0]}/recit`;
  },
  async document(f) {
    const p = S.route.p, r = await envoyer(`${base()}/document`, f[0]);
    if (r.planches > 1) {
      if (await confirmer(`Ce document contient ${r.planches} planches`, "Créez une planche pour chacune dans le projet, ou mettez tout le texte dans celle-ci en annulant.", `Créer ${r.planches} planches`)) {
        await envoyer(`/projets/${p}/document`, f[0]);
        location.hash = `#/p/${p}`;
        return;
      }
    }
    if ($("#recit").value.trim() && !await confirmer("Remplacer le récit ?", "Le texte du document prendra la place du récit actuel.", "Remplacer")) return;
    // un document avec des plans décrit des dessins : la planche encore vide change de mode
    const plans = /^\s*(?:plan|shot)\s*n?°?\s*\d+/im.test(r.texte);
    if (plans && S.planche.mode === "histoire" && !S.planche.nb_cases && await confirmer("Ce document décrit des plans", "Voulez-vous animer vos propres dessins, un par plan ? Annulez pour que l'atelier crée les images.", "Utiliser mes dessins")) await api("PATCH", base(), { mode: "dessins" });
    ecrireRecit(r.texte);
    await toutVider();
  },
  dessins: deposerDessins,
  dessin: (f, el) => envoyer(`${base()}/dessins/${el.dataset.n}`, f[0]),
  "image-case": f => envoyer(`${base()}/cases/${S.route.n}/image`, f[0]),
};
document.addEventListener("change", async e => {
  const el = e.target, quoi = el.dataset?.depot;
  if (!quoi || !el.files.length) return;
  const f = [...el.files];
  el.value = "";
  try { await DEPOTS[quoi](f, el); } catch (x) { avis(x.message, true); }
  await surveiller();
});

// ---------- glisser-déposer ----------
let glisse = null;
const cibleDe = e => glisse?.type === "planche" ? e.target.closest?.('[data-glisse="planche"]') : e.target.closest?.("[data-emplacement]");
document.addEventListener("dragstart", e => {
  const el = e.target.closest?.("[data-glisse]");
  if (!el) return;
  glisse = { type: el.dataset.glisse, id: el.dataset.id };
  e.dataTransfer.effectAllowed = "move";
  e.dataTransfer.setData("text/plain", el.dataset.id);
});
document.addEventListener("dragend", () => { glisse = null; $(".cible")?.classList.remove("cible"); });
document.addEventListener("dragover", e => {
  const fichiers = e.dataTransfer.types.includes("Files");
  if (!glisse && !fichiers) return;
  e.preventDefault();                       // sans cela, le navigateur ouvrirait l'image déposée
  $(".cible")?.classList.remove("cible");
  cibleDe(e)?.classList.add("cible");
});
document.addEventListener("drop", async e => {
  const c = cibleDe(e), g = glisse, fichiers = [...e.dataTransfer.files];
  if (!g && !fichiers.length) return;
  e.preventDefault();
  $(".cible")?.classList.remove("cible");
  glisse = null;
  try {
    if (g?.type === "planche" && c && c.dataset.id !== g.id) {
      const o = S.projet.planches.map(p => p.id), vers = o.indexOf(c.dataset.id);
      o.splice(vers, 0, ...o.splice(o.indexOf(g.id), 1));
      await api("PATCH", `/projets/${S.projet.id}`, { ordre: o });
    } else if (g?.type === "dessin" && c && c.dataset.emplacement !== g.id) await api("POST", `${base()}/dessins/echanger`, { de: +g.id, vers: +c.dataset.emplacement });
    else if (!g && S.route.page === "planche") {
      if (/\.(docx|txt)$/i.test(fichiers[0].name) && S.route.onglet === "recit") await DEPOTS.document(fichiers);
      else if (S.route.onglet === "dessins") await (c && fichiers.length === 1 ? envoyer(`${base()}/dessins/${c.dataset.emplacement}`, fichiers[0]) : deposerDessins(fichiers));
    } else if (!g && S.route.page === "projet" && /\.(docx|txt)$/i.test(fichiers[0].name)) await DEPOTS["document-projet"](fichiers);
  } catch (x) { avis(x.message, true); }
  await surveiller();
});

// ---------- clavier ----------
document.addEventListener("keydown", e => {
  if (e.ctrlKey || e.metaKey || e.altKey || $("#dialogue").open || /INPUT|TEXTAREA|SELECT|VIDEO/.test(e.target.nodeName) || S.route.onglet !== "cases" || !S.route.n) return;
  const n = S.route.n, total = S.planche.nb_cases;
  if (e.key === "Escape") location.hash = lienPlanche("cases");
  if (e.key === "ArrowRight" && n < total) location.hash = lienPlanche("cases", n + 1);
  if (e.key === "ArrowLeft" && n > 1) location.hash = lienPlanche("cases", n - 1);
});

// ---------- démarrage ----------
const sombre = matchMedia("(prefers-color-scheme: dark)");
function theme() {
  const t = localStorage.theme || "auto";
  document.documentElement.dataset.theme = t === "auto" ? (sombre.matches ? "sombre" : "clair") : t;
}
sombre.addEventListener("change", theme);
theme();
addEventListener("hashchange", naviguer);
naviguer().then(surveiller);
voirSysteme();
setInterval(surveiller, 1500);
setInterval(voirSysteme, 15000);
