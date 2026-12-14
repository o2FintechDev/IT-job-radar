"use strict";

// --- Description des champs du profil (miroir de app/profile/schema.py) ---------------

const CONTRACTS = ["CDI", "CDD", "Alternance", "Stage", "Freelance", "Intérim", "Fonction publique"];
const LEVELS = ["Notions", "Intermédiaire", "Avancé", "Expert"];
const LANGUAGE_LEVELS = ["Natif", "C2", "C1", "B2", "B1", "A2", "A1"];
const DATE = { type: "text", placeholder: "AAAA-MM" };

const OBJECT_SECTIONS = [
  {
    key: "identity", title: "Identité et coordonnées", open: true,
    fields: [
      { name: "first_name", label: "Prénom" }, { name: "last_name", label: "Nom" },
      { name: "email", label: "E-mail", type: "email" }, { name: "phone", label: "Téléphone", type: "tel" },
      { name: "address", label: "Adresse" }, { name: "postal_code", label: "Code postal" },
      { name: "city", label: "Ville" }, { name: "country", label: "Pays" },
      { name: "linkedin_url", label: "LinkedIn", type: "url" }, { name: "github_url", label: "GitHub", type: "url" },
      { name: "portfolio_url", label: "Portfolio", type: "url" },
      { name: "work_authorization", label: "Autorisation de travail en France" },
      { name: "driving_license", label: "Permis B", type: "bool" },
      { name: "has_vehicle", label: "Véhiculé(e)", type: "bool" },
    ],
  },
  {
    key: "headline", title: "Titre et accroche",
    fields: [
      { name: "current_title", label: "Titre du CV" },
      { name: "seniority", label: "Séniorité", type: "select", options: ["Junior", "Confirmé", "Senior", "Expert"] },
      { name: "years_of_experience", label: "Années d'expérience", type: "number" },
      { name: "summary", label: "Accroche", type: "textarea", wide: true },
    ],
  },
  {
    key: "job_search", title: "Recherche d'emploi (critères)",
    fields: [
      { name: "target_roles", label: "Postes visés (un par ligne)", type: "list" },
      { name: "contract_types", label: "Contrats acceptés", type: "multi", options: CONTRACTS },
      { name: "locations", label: "Lieux acceptés (un par ligne)", type: "list" },
      { name: "remote_preference", label: "Télétravail", type: "select", options: ["Sur site", "Hybride", "Télétravail complet", "Indifférent"] },
      { name: "mobility", label: "Mobilité" },
      { name: "salary_min", label: "Salaire brut annuel minimum (€)", type: "number" },
      { name: "salary_target", label: "Salaire brut annuel souhaité (€)", type: "number" },
      { name: "availability", label: "Disponibilité" },
      { name: "notice_period", label: "Préavis" },
      { name: "company_size", label: "Type d'entreprise", type: "select", options: ["Indifférent", "Start-up", "PME", "ETI", "Grand groupe", "Secteur public"] },
      { name: "travel_ok", label: "Accepte les déplacements", type: "bool" },
      { name: "sectors_wanted", label: "Secteurs souhaités", type: "list" },
      { name: "sectors_excluded", label: "Secteurs exclus", type: "list" },
      { name: "companies_excluded", label: "Entreprises exclues", type: "list" },
    ],
  },
];

const LIST_SECTIONS = [
  {
    key: "experiences", title: "Expériences professionnelles", empty: "Aucune expérience professionnelle",
    itemTitle: (it) => [it.job_title, it.company].filter(Boolean).join(" · ") || "Nouvelle expérience",
    fields: [
      { name: "job_title", label: "Poste" }, { name: "company", label: "Entreprise" },
      { name: "sector", label: "Secteur" }, { name: "city", label: "Ville" },
      { name: "contract_type", label: "Contrat", type: "select", options: CONTRACTS },
      { name: "start_date", label: "Début", ...DATE }, { name: "end_date", label: "Fin", ...DATE },
      { name: "team_size", label: "Taille de l'équipe", type: "number" },
      { name: "current", label: "Poste actuel", type: "bool" },
      { name: "management", label: "Encadrement", type: "bool" },
      { name: "description", label: "Missions", type: "textarea", wide: true },
      { name: "achievements", label: "Réalisations (une par ligne)", type: "list", wide: true },
      { name: "technologies", label: "Technologies (une par ligne)", type: "list", wide: true },
    ],
  },
  {
    key: "education", title: "Formations", empty: "Aucune formation diplômante",
    itemTitle: (it) => [it.degree, it.field, it.school].filter(Boolean).join(" · ") || "Nouvelle formation",
    fields: [
      { name: "degree", label: "Diplôme" }, { name: "field", label: "Spécialité" },
      { name: "school", label: "Établissement" }, { name: "city", label: "Ville" },
      { name: "level", label: "Niveau", type: "select", options: ["Bac", "Bac+2", "Bac+3", "Bac+4", "Bac+5", "Doctorat"] },
      { name: "honours", label: "Mention" },
      { name: "start_date", label: "Début", ...DATE }, { name: "end_date", label: "Fin", ...DATE },
      { name: "in_progress", label: "En cours", type: "bool" },
      { name: "work_study", label: "Alternance", type: "bool" },
      { name: "description", label: "Contenu, projets, mémoire", type: "textarea", wide: true },
    ],
  },
  {
    key: "certifications", title: "Certifications", empty: "Aucune certification",
    itemTitle: (it) => [it.name, it.issuer].filter(Boolean).join(" · ") || "Nouvelle certification",
    fields: [
      { name: "name", label: "Nom" }, { name: "issuer", label: "Organisme" },
      { name: "obtained_date", label: "Obtention", ...DATE }, { name: "expiry_date", label: "Expiration", ...DATE },
      { name: "credential_id", label: "Numéro" }, { name: "url", label: "Lien de vérification", type: "url" },
    ],
  },
  {
    key: "languages", title: "Langues", empty: "Aucune langue étrangère",
    itemTitle: (it) => [it.language, it.level].filter(Boolean).join(" · ") || "Nouvelle langue",
    fields: [
      { name: "language", label: "Langue" },
      { name: "level", label: "Niveau", type: "select", options: LANGUAGE_LEVELS },
      { name: "certificate", label: "Test ou certificat" },
    ],
  },
  {
    key: "projects", title: "Projets", empty: "Aucun projet personnel",
    itemTitle: (it) => it.name || "Nouveau projet",
    fields: [
      { name: "name", label: "Nom" },
      { name: "context", label: "Contexte", type: "select", options: ["Personnel", "Études", "Professionnel", "Open source"] },
      { name: "url", label: "Lien", type: "url" },
      { name: "description", label: "Description", type: "textarea", wide: true },
      { name: "technologies", label: "Technologies (une par ligne)", type: "list", wide: true },
    ],
  },
  {
    key: "volunteering", title: "Bénévolat", empty: "Aucune activité bénévole",
    itemTitle: (it) => [it.role, it.organization].filter(Boolean).join(" · ") || "Nouvelle activité",
    fields: [
      { name: "role", label: "Rôle" }, { name: "organization", label: "Association" },
      { name: "start_date", label: "Début", ...DATE }, { name: "end_date", label: "Fin", ...DATE },
      { name: "description", label: "Description", type: "textarea", wide: true },
    ],
  },
];

const STRING_LISTS = [
  { key: "interests", title: "Centres d'intérêt" },
  { key: "awards", title: "Prix et distinctions" },
  { key: "publications", title: "Publications" },
];

// --- État et utilitaires -------------------------------------------------------------

const state = { profile: null, dirty: false, open: new Set(["identity"]) };
const $ = (id) => document.getElementById(id);

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key === "class") el.className = value;
    else if (key in el && key !== "list") el[key] = value;
    else el.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

function toast(message, isError = false) {
  const el = $("toast");
  el.textContent = message;
  el.className = isError ? "toast error" : "toast";
  el.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { el.hidden = true; }, isError ? 6000 : 2500);
}

async function api(path, options = {}) {
  const response = await fetch(path, options);
  if (response.status === 204) return null; // succès sans contenu
  const body = response.headers.get("content-type")?.includes("json") ? await response.json() : null;
  if (!response.ok) {
    const detail = body?.detail;
    const message = typeof detail === "string" ? detail
      : Array.isArray(detail) ? detail.map((d) => d.msg).join(" ; ") : `Erreur ${response.status}`;
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }
  return body;
}

const json = (method, body) => ({
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});

function markDirty() {
  state.dirty = true;
  $("dirty").hidden = false;
}

// --- Champs de formulaire --------------------------------------------------------------

function inputFor(spec, value, onChange) {
  const type = spec.type || "text";
  if (type === "bool") {
    return h("input", { type: "checkbox", checked: !!value, onchange: (e) => onChange(e.target.checked) });
  }
  if (type === "textarea") {
    return h("textarea", { rows: 3, value: value ?? "", oninput: (e) => onChange(e.target.value || null) });
  }
  if (type === "list") {
    return h("textarea", {
      rows: 3, value: (value || []).join("\n"), placeholder: spec.placeholder || "",
      oninput: (e) => onChange(e.target.value.split("\n").map((s) => s.trim()).filter(Boolean)),
    });
  }
  if (type === "select") {
    const options = [...spec.options];
    if (value && !options.includes(value)) options.unshift(value);
    return h("select", { onchange: (e) => onChange(e.target.value || null) },
      h("option", { value: "" }, "—"),
      options.map((o) => h("option", { value: o, selected: o === value }, o)));
  }
  if (type === "multi") {
    const selected = new Set(value || []);
    return h("div", { class: "chips" }, spec.options.map((o) => h("label", { class: "chip" },
      h("input", {
        type: "checkbox", checked: selected.has(o),
        onchange: (e) => {
          e.target.checked ? selected.add(o) : selected.delete(o);
          onChange(spec.options.filter((x) => selected.has(x)));
        },
      }), o)));
  }
  if (type === "number") {
    return h("input", {
      type: "number", value: value ?? "", step: "any",
      oninput: (e) => onChange(e.target.value === "" ? null : Number(e.target.value)),
    });
  }
  return h("input", {
    type, value: value ?? "", placeholder: spec.placeholder || "",
    oninput: (e) => onChange(e.target.value.trim() || null),
  });
}

function field(spec, obj, changed = markDirty) {
  const input = inputFor(spec, obj[spec.name], (v) => { obj[spec.name] = v; changed(); });
  const wide = spec.wide || ["list", "multi", "textarea"].includes(spec.type);
  if (spec.type === "bool") return h("label", { class: "field check" }, input, h("span", {}, spec.label));
  return h("label", { class: `field${wide ? " wide" : ""}` }, h("span", {}, spec.label), input);
}

// --- Sections du profil ------------------------------------------------------------------

function section(key, title, count, ...body) {
  return h("details", {
    class: "section", open: state.open.has(key),
    ontoggle: (e) => (e.target.open ? state.open.add(key) : state.open.delete(key)),
  }, h("summary", {}, title, count !== null ? h("span", { class: "count" }, `(${count})`) : null),
  h("div", { class: "section-body" }, ...body));
}

function sourceBadge(source) {
  const labels = { cv: "CV", utilisateur: "toi", suggestion: "suggestion" };
  return h("span", { class: `badge ${source || "cv"}` }, labels[source] || "CV");
}

function relevanceControl(cert) {
  const value = cert.relevance_set_by_user ? (cert.relevant ? "yes" : "no") : "auto";
  const select = h("select", {
    onchange: (e) => {
      cert.relevance_set_by_user = e.target.value !== "auto";
      if (e.target.value !== "auto") {
        cert.relevant = e.target.value === "yes";
        cert.relevance_reason = "Choix de l'utilisateur.";
      }
      markDirty();
    },
  }, [["auto", "Automatique"], ["yes", "Oui"], ["no", "Non"]].map(([v, l]) =>
    h("option", { value: v, selected: v === value }, l)));
  return h("div", { class: "field wide" },
    h("span", {}, "Mettre en avant dans les candidatures"),
    select,
    h("span", { class: "muted" }, cert.relevance_reason || ""));
}

function renderListSection(spec) {
  const items = state.profile[spec.key];
  const empty = state.profile.confirmed_empty.includes(spec.key);
  const list = items.map((item, index) => {
    const notRelevant = spec.key === "certifications" && item.relevant === false;
    return h("div", { class: `item${notRelevant ? " not-relevant" : ""}` },
      h("div", { class: "item-head" },
        h("span", { class: "item-title" }, spec.itemTitle(item), " ",
          spec.key === "certifications" ? sourceBadge(item.source) : null, " ",
          notRelevant ? h("span", { class: "badge off" }, "non mise en avant") : null,
          item.relevant === true ? h("span", { class: "badge ok" }, "utile") : null),
        h("button", {
          class: "link danger", title: "Supprimer",
          onclick: () => { items.splice(index, 1); markDirty(); renderSections(); },
        }, "Supprimer")),
      h("div", { class: "grid" },
        spec.fields.map((f) => field(f, item)),
        spec.key === "certifications" ? relevanceControl(item) : null));
  });
  return section(spec.key, spec.title, items.length,
    empty && !items.length ? h("p", { class: "empty-note" }, spec.empty) : null,
    list,
    h("button", {
      onclick: () => {
        const blank = Object.fromEntries(spec.fields.map((f) => [f.name, ["list", "multi"].includes(f.type) ? [] : f.type === "bool" ? false : null]));
        if (spec.key === "certifications") Object.assign(blank, { source: "utilisateur", relevance_set_by_user: false });
        if (spec.key === "languages") blank.language = "";
        items.push(blank);
        state.profile.confirmed_empty = state.profile.confirmed_empty.filter((s) => s !== spec.key);
        state.open.add(spec.key);
        markDirty();
        renderSections();
      },
    }, "+ Ajouter"));
}

function renderSkills(key, title, withLevel) {
  const skills = state.profile[key];
  const nameInput = h("input", { placeholder: "Ajouter une compétence" });
  const add = () => {
    const name = nameInput.value.trim();
    if (!name) return;
    if (!skills.some((s) => s.name.toLowerCase() === name.toLowerCase())) {
      skills.push({ name, category: null, level: null, years: null, evidence: null, source: "utilisateur" });
      markDirty();
    }
    renderSections();
  };
  nameInput.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); add(); } });
  const rows = skills.map((skill, index) => h("tr", {},
    h("td", {}, inputFor({}, skill.name, (v) => { skill.name = v || ""; markDirty(); })),
    withLevel ? h("td", {}, inputFor({ type: "select", options: LEVELS }, skill.level, (v) => { skill.level = v; markDirty(); })) : null,
    withLevel ? h("td", { style: "width:80px" }, inputFor({ type: "number" }, skill.years, (v) => { skill.years = v; markDirty(); })) : null,
    h("td", {}, inputFor({ placeholder: "où ?" }, skill.evidence, (v) => { skill.evidence = v; markDirty(); })),
    h("td", {}, sourceBadge(skill.source)),
    h("td", {}, h("button", { class: "link danger", title: "Supprimer", onclick: () => { skills.splice(index, 1); markDirty(); renderSections(); } }, "×"))));
  return section(key, title, skills.length,
    skills.length ? h("table", { class: "skills" },
      h("thead", {}, h("tr", {}, h("th", {}, "Compétence"), withLevel ? [h("th", {}, "Niveau"), h("th", {}, "Années")] : null,
        h("th", {}, "Utilisée où"), h("th", {}, "Source"), h("th", {}))),
      h("tbody", {}, rows)) : null,
    h("div", { class: "add-row" }, nameInput, h("button", { onclick: add }, "Ajouter")));
}

function renderSections() {
  const p = state.profile;
  const container = $("sections");
  container.replaceChildren(
    ...OBJECT_SECTIONS.slice(0, 2).map((s) => section(s.key, s.title, null, h("div", { class: "grid" }, s.fields.map((f) => field(f, p[s.key]))))),
    renderSkills("hard_skills", "Compétences techniques", true),
    renderSkills("soft_skills", "Savoir-être", false),
    ...LIST_SECTIONS.map(renderListSection),
    ...STRING_LISTS.map((s) => section(s.key, s.title, p[s.key].length,
      field({ name: s.key, label: "Un élément par ligne", type: "list" }, p))),
    section(OBJECT_SECTIONS[2].key, OBJECT_SECTIONS[2].title, null,
      h("div", { class: "grid" }, OBJECT_SECTIONS[2].fields.map((f) => field(f, p.job_search)))),
  );
}

// --- Chargement, import, enregistrement --------------------------------------------------

function applyResponse(data) {
  state.profile = data.profile;
  state.dirty = false;
  $("dirty").hidden = true;
  $("workspace").hidden = false;
  $("progress").hidden = false;
  $("progress-score").textContent = data.completeness.score;
  $("progress-bar").style.width = `${data.completeness.score}%`;
  $("progress").title = data.completeness.missing.length
    ? `À compléter : ${data.completeness.missing.join(", ")}` : "Profil complet";
  if (data.cv) {
    const date = data.cv.uploaded_at ? new Date(data.cv.uploaded_at).toLocaleDateString("fr-FR") : "";
    $("cv-info").textContent = `CV actuel : ${data.cv.filename}${date ? ` (importé le ${date})` : ""}`;
    $("upload-title").textContent = "Ton CV";
    $("dropzone-label").innerHTML = "Remplacer par un nouveau CV : <u>choisir un fichier</u>";
    $("upload").classList.add("compact");
    $("rescan").hidden = !state.lastFile;
  }
  renderSections();
  renderQuestion(data.next_question);
}

async function load() {
  try {
    applyResponse(await api("/profile"));
    say("bot", "Re-bonjour ! Je reprends là où on s'était arrêtés.");
  } catch (error) {
    // 404 : aucun profil, on propose l'import. Toute autre erreur : le profil existe
    // peut-être, ne surtout pas redemander le CV.
    if (error.status !== 404) {
      state.loadFailed = true;
      $("load-error-detail").textContent = `Détail : ${error.message}`;
    }
  }
}

async function upload(file, force = false) {
  const zone = $("dropzone");
  const label = $("dropzone-label").innerHTML;
  zone.classList.add("busy");
  $("dropzone-label").textContent = "Analyse du CV en cours… (une minute environ)";
  try {
    const form = new FormData();
    form.append("file", file);
    const data = await api(`/profile/cv${force ? "?force=true" : ""}`, { method: "POST", body: form });
    state.lastFile = file;
    applyResponse(data);
    if (data.rescanned === false) {
      toast("Ce CV a déjà été analysé : profil existant conservé.");
    } else {
      if (data.analyzed_by) say("bot", `CV analysé avec ${data.analyzed_by}.`);
      say("bot", "J'ai lu ton CV et rempli ton profil. Vérifie les informations à gauche ; je vais te poser quelques questions pour compléter ce qui manque.");
    }
  } catch (error) {
    $("dropzone-label").innerHTML = label;
    toast(error.message, true);
  } finally {
    zone.classList.remove("busy");
  }
}

async function save() {
  try {
    applyResponse(await api("/profile", json("PUT", state.profile)));
    toast("Profil enregistré.");
  } catch (error) {
    toast(error.message, true);
  }
}

async function saveIfDirty() {
  if (state.dirty) await api("/profile", json("PUT", state.profile)).then(applyResponse);
}

// --- Assistant -----------------------------------------------------------------------------

function say(who, text) {
  const chat = $("chat");
  chat.append(h("div", { class: `bubble ${who}` }, text));
  chat.scrollTop = chat.scrollHeight;
}

async function answer(question, value, skip = false, summary = "") {
  try {
    await saveIfDirty();
    if (summary) say("user", summary);
    const data = await api("/profile/assistant/answer", json("POST", { question_id: question.id, value, skip }));
    applyResponse(data);
  } catch (error) {
    say("error", error.message);
  }
}

function questionForm(question) {
  const values = Object.fromEntries(question.fields.map((f) => [f.name, f.value ?? (["list", "multiselect"].includes(f.type) ? [] : null)]));
  const typeMap = { multiselect: "multi", checkbox: "bool", month: "text" };
  const fields = question.fields.map((f) => field({
    ...f, type: typeMap[f.type] || f.type,
    label: f.required ? `${f.label} *` : f.label,
    placeholder: f.type === "month" ? "AAAA-MM" : f.placeholder,
  }, values, () => {}));
  // Les champs du formulaire de l'assistant ne touchent pas au profil affiché.
  return { node: h("div", { class: "grid" }, fields), values };
}

function renderQuestion(question) {
  const box = $("question");
  if (!question) {
    box.replaceChildren(h("p", { class: "done" }, "✓ Plus de question pour le moment. Tu peux m'écrire ci-dessous pour ajouter autre chose."));
    return;
  }
  const later = h("button", { onclick: () => answer(question, null, true, "Plus tard") },
    question.id === "skills.suggest" ? "Ne plus proposer" : "Plus tard");
  let body;
  let actions;
  if (question.kind === "yes_no") {
    actions = [
      h("button", { class: "primary", onclick: () => answer(question, true, false, "Oui") }, "Oui"),
      h("button", { onclick: () => answer(question, false, false, "Non") }, "Non"),
    ];
  } else if (question.kind === "form") {
    const form = questionForm(question);
    body = form.node;
    actions = [h("button", { class: "primary", onclick: () => answer(question, form.values, false, "Réponse envoyée") }, "Valider")];
  } else if (question.kind === "choices") {
    const selected = new Set();
    body = h("div", { class: "chips" }, question.choices.map((c) => h("label", { class: "chip", title: c.hint || "" },
      h("input", { type: "checkbox", onchange: (e) => (e.target.checked ? selected.add(c.value) : selected.delete(c.value)) }),
      c.label, c.hint ? h("small", {}, c.hint) : null)));
    actions = [h("button", {
      class: "primary",
      onclick: () => answer(question, [...selected], false, selected.size ? [...selected].join(", ") : "Aucune"),
    }, "Valider")];
  } else {
    const text = h("textarea", { rows: 3 });
    body = text;
    actions = [h("button", { class: "primary", onclick: () => answer(question, text.value, false, text.value) }, "Valider")];
  }
  box.replaceChildren(h("div", { class: "question" },
    h("div", { class: "prompt" }, question.prompt),
    question.help ? h("div", { class: "help muted" }, question.help) : null,
    body,
    h("div", { class: "question-actions" }, actions, question.skippable ? later : null)));
}

async function sendMessage(event) {
  event.preventDefault();
  const input = $("chat-text");
  const message = input.value.trim();
  if (!message) return;
  input.value = "";
  say("user", message);
  try {
    await saveIfDirty();
    const data = await api("/profile/assistant/message", json("POST", { message }));
    applyResponse(data);
    say("bot", data.reply);
  } catch (error) {
    say("error", error.message);
  }
}

// --- Formations ----------------------------------------------------------------------------

function resourceList(resources) {
  if (!resources?.length) return null;
  return h("ul", {}, resources.map((r) => h("li", {},
    r.url ? h("a", { href: r.url, target: "_blank", rel: "noopener noreferrer" }, r.title) : r.title,
    r.provider ? ` · ${r.provider}` : "",
    r.free ? h("span", { class: "badge ok" }, "gratuit") : null,
    r.certification ? h("span", { class: "badge suggestion" }, "certification") : null,
    r.why ? h("div", { class: "muted" }, r.why) : null)));
}

async function loadTraining() {
  const box = $("training");
  box.replaceChildren(h("p", { class: "muted" }, "Analyse des offres…"));
  try {
    await saveIfDirty();
    const t = await api("/profile/training");
    const parts = [];
    if (!t.target_categories.length) {
      parts.push(h("p", {}, "Indique tes postes visés (section Recherche d'emploi) pour comparer ton profil aux bonnes offres."));
    }
    parts.push(h("p", { class: "muted" }, `${t.jobs_analyzed} offres analysées${t.target_categories.length ? ` (familles : ${t.target_categories.join(", ")})` : ""}.`));
    if (t.strengths.length) {
      parts.push(h("h3", {}, "Tes atouts demandés"),
        h("div", { class: "chips" }, t.strengths.map((s) => h("span", { class: "badge ok" }, `${s.skill} · ${s.demand_pct} %`))));
    }
    if (t.skill_gaps.length) {
      parts.push(h("h3", {}, "Compétences demandées absentes de ton profil"),
        h("p", { class: "muted" }, "Si tu les maîtrises déjà, ajoute-les à ton profil ; sinon, voici de quoi te former."));
      for (const gap of t.skill_gaps) {
        parts.push(h("div", { class: "gap" },
          h("div", { class: "gap-head" }, h("strong", {}, gap.skill), h("span", { class: "muted" }, `citée dans ${gap.demand_pct} % des offres`)),
          h("div", { class: "meter" }, h("div", { style: `width:${Math.min(gap.demand_pct, 100)}%` })),
          resourceList(gap.resources)));
      }
    } else if (t.jobs_analyzed) {
      parts.push(h("p", {}, "Aucune compétence fréquemment demandée ne manque à ton profil."));
    }
    if (t.certifications.length) {
      parts.push(h("h3", {}, "Certifications qui renforceraient ton profil"), resourceList(t.certifications));
    }
    for (const advice of t.advice) {
      parts.push(h("h3", {}, "Conseil"), h("p", {}, advice.message), resourceList(advice.resources));
    }
    parts.push(h("h3", {}, "Financer une formation"), resourceList(t.funding));
    box.replaceChildren(...parts);
  } catch (error) {
    box.replaceChildren(h("p", { class: "muted" }, error.message));
  }
}

// --- Événements ----------------------------------------------------------------------------

$("cv-file").addEventListener("change", (e) => { if (e.target.files[0]) upload(e.target.files[0]); e.target.value = ""; });
const dropzone = $("dropzone");
dropzone.addEventListener("dragover", (e) => { e.preventDefault(); dropzone.classList.add("over"); });
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("over"));
dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropzone.classList.remove("over");
  if (e.dataTransfer.files[0]) upload(e.dataTransfer.files[0]);
});
$("rescan").addEventListener("click", () => upload(state.lastFile, true));
$("save").addEventListener("click", save);
$("chat-form").addEventListener("submit", sendMessage);
$("chat-text").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("chat-form").requestSubmit(); }
});
$("restart").addEventListener("click", async () => {
  try { applyResponse(await api("/profile/assistant/restart", { method: "POST" })); } catch (error) { toast(error.message, true); }
});
$("load-training").addEventListener("click", loadTraining);
window.addEventListener("beforeunload", (e) => { if (state.dirty) e.preventDefault(); });
$("retry").addEventListener("click", () => location.reload());

// Au démarrage : le profil s'il existe, sinon l'import du CV.
load().then(() => {
  $(state.loadFailed ? "load-error" : "view-profile").hidden = false;
});
