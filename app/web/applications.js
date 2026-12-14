"use strict";

// Onglets « Candidatures » et « Analyse » (utilise h, api, json, toast et $ de app.js).

const APPLICATION_STATUS = {
  waiting: "En attente", replied: "Réponse reçue", interview: "Entretien",
  offer: "Proposition d'embauche", refused: "Refus", withdrawn: "Abandonnée",
};
const applicationsState = { items: [], open: new Set() };

const longDate = (value) => new Date(`${value}T12:00`).toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" });
const numericDate = (value) => (value ? new Date(`${value}T12:00`).toLocaleDateString("fr-FR") : "—");
const plural = (n, word) => `${decimal(n)} ${word}${Math.abs(n) >= 2 ? "s" : ""}`;
const decimal = (n) => n.toLocaleString("fr-FR", { maximumFractionDigits: 1 });

// --- Candidatures ----------------------------------------------------------------------

async function updateApplication(item, changes) {
  try {
    Object.assign(item, await api(`/applications/${item.id}`, json("PATCH", changes)));
    toast("Candidature mise à jour.");
  } catch (error) {
    toast(error.message, true);
  }
  // Après une erreur, réaffiche les valeurs réellement enregistrées.
  renderApplications();
}

async function removeApplication(item) {
  if (!confirm(`Retirer « ${item.title} » de tes candidatures ? Les dates et notes saisies seront effacées.`)) return;
  try {
    await api(`/applications/${item.id}`, { method: "DELETE" });
    toast("Candidature retirée. L'offre est de nouveau dans « Offres du jour ».");
    loadApplications();
  } catch (error) {
    toast(error.message, true);
  }
}

function waitingLabel(item) {
  if (item.response_delay !== null) {
    return item.response_delay === 0 ? "Réponse le jour même" : `Réponse en ${plural(item.response_delay, "jour")}`;
  }
  if (item.days_waiting === null) return null;
  return item.days_waiting === 0 ? "Envoyée aujourd'hui" : `Sans réponse depuis ${plural(item.days_waiting, "jour")}`;
}

function applicationCard(item) {
  const labelled = (label, input, wide = false) => h("label", { class: `field${wide ? " wide" : ""}` }, h("span", {}, label), input);
  const dateInput = (name, label) => labelled(label, h("input", {
    type: "date", value: item[name] || "", min: name === "applied_on" ? "" : item.applied_on,
    onchange: (e) => updateApplication(item, { [name]: e.target.value || null }),
  }));
  const meta = [item.location || item.region, item.contract, item.remote && REMOTE[item.remote], item.salary,
    item.manual ? sourceText(item.source_label) : null].filter(Boolean).join(" · ");
  const row = (label, content) => (content ? [h("dt", {}, label), h("dd", {}, content)] : null);
  const url = safeUrl(item.url);
  return h("article", { class: "card offer" },
    h("div", { class: "offer-head" },
      h("div", {},
        h("h3", {}, item.title),
        h("div", {}, item.company || "Secteur public"),
        h("p", { class: "muted offer-meta" }, meta)),
      h("div", { class: `score${item.score >= 75 ? " high" : ""}` }, Math.round(item.score), h("small", {}, " /100"))),
    h("p", { class: "application-line" },
      `Postulé le ${longDate(item.applied_on)}`,
      waitingLabel(item) ? ` · ${waitingLabel(item)}` : "",
      item.to_follow_up ? h("span", { class: "badge suggestion" }, "à relancer") : null),
    h("div", { class: "grid" },
      labelled("Étape", h("select", { onchange: (e) => updateApplication(item, { status: e.target.value }) },
        Object.entries(APPLICATION_STATUS).map(([value, label]) => h("option", { value, selected: value === item.status }, label)))),
      dateInput("applied_on", "Date de candidature"),
      dateInput("response_on", "Date de la première réponse"),
      dateInput("interview_on", "Date d'entretien"),
      labelled("Notes (contact, salaire évoqué, prochaine étape...)", h("textarea", {
        rows: 2, value: item.notes || "",
        onchange: (e) => updateApplication(item, { notes: e.target.value.trim() || null }),
      }), true)),
    h("details", {
      class: "application-details", open: applicationsState.open.has(item.id),
      ontoggle: (e) => (e.target.open ? applicationsState.open.add(item.id) : applicationsState.open.delete(item.id)),
    },
    h("summary", {}, "Informations de l'offre"),
    h("dl", {},
      row("Tu as", item.matched_skills.join(", ")),
      row("Il te manque", item.missing_skills.join(", ")),
      row("Expérience", item.experience_required === null ? "non précisée"
        : item.experience_required === 0 ? "débutant accepté" : plural(item.experience_required, "an")),
      row("Région", item.region),
      row("Publiée le", item.published_at && new Date(item.published_at).toLocaleDateString("fr-FR")),
      row("Note", `Compétences ${Math.round(item.skill_score)}/40 · Métier ${Math.round(item.role_score)}/25 · Expérience ${Math.round(item.experience_score)}/15 · Lieu ${Math.round(item.location_score)}/15 · Contrat ${Math.round(item.contract_score)}/5`)),
    h("div", { class: "description" }, item.description)),
    h("div", { class: "offer-actions" },
      url ? h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, "Voir l'annonce") : null,
      h("button", { class: "link danger", onclick: () => removeApplication(item) }, "Retirer (erreur)")));
}

function renderApplications() {
  const { items } = applicationsState;
  const select = $("applications-filter");
  const filter = select.value;
  const late = items.filter((i) => i.to_follow_up).length;
  const options = [["", `Toutes (${items.length})`]];
  if (late || filter === "late") options.push(["late", `À relancer (${late})`]);
  for (const [value, label] of Object.entries(APPLICATION_STATUS)) {
    const count = items.filter((i) => i.status === value).length;
    if (count || filter === value) options.push([value, `${label} (${count})`]);
  }
  select.replaceChildren(...options.map(([value, label]) => h("option", { value, selected: value === filter }, label)));
  select.hidden = !items.length;
  $("applications-info").textContent = items.length
    ? `${plural(items.length, "candidature")}, de la plus ancienne à la plus récente.` : "";
  const shown = items.filter((i) => !filter || (filter === "late" ? i.to_follow_up : i.status === filter));
  $("applications").replaceChildren(...(shown.length ? shown.map(applicationCard) : [h("p", { class: "card" },
    items.length ? "Aucune candidature à cette étape."
      : "Aucune candidature pour le moment. Clique sur « J'ai postulé » dans « Offres du jour » : l'offre sera enregistrée ici.")]));
}

async function loadApplications() {
  try {
    applicationsState.items = await api("/applications");
    renderApplications();
  } catch (error) {
    toast(error.message, true);
  }
}

$("applications-filter").addEventListener("change", renderApplications);

// --- Analyse -----------------------------------------------------------------------------

const kpi = (label, value, note = "") => h("div", { class: "card kpi" },
  h("div", { class: "kpi-label" }, label), h("div", { class: "kpi-value" }, value), h("div", { class: "muted" }, note));

const panel = (title, note, ...body) => h("section", { class: "card panel" },
  h("h2", {}, title), note ? h("p", { class: "muted" }, note) : null, ...body);

/** Barres horizontales : une seule mesure, donc une seule couleur, valeur au bout. */
function bars(rows, { max = Math.max(...rows.map((r) => r.value)), text = (r) => r.value, hint = () => "" } = {}) {
  return h("ul", { class: "bars" }, rows.map((r) => h("li", { title: [r.label, hint(r)].filter(Boolean).join(" : ") },
    h("span", { class: "bar-label" }, r.label),
    h("span", { class: "bar-track" }, h("span", { class: "bar-fill", style: `width:${max ? (100 * r.value) / max : 0}%` })),
    h("span", { class: "bar-value" }, text(r)))));
}

function weekChart(weeks) {
  const max = Math.max(...weeks.map((w) => w.count));
  return h("ol", { class: "weeks" }, weeks.map((w) => {
    const label = new Date(`${w.week}T12:00`).toLocaleDateString("fr-FR", { day: "numeric", month: "short" });
    return h("li", { title: `Semaine du ${label} : ${plural(w.count, "candidature")}` },
      h("span", { class: "week-plot" },
        h("span", { class: "week-value" }, w.count || ""),
        h("span", { class: "week-bar", style: `height:${(100 * w.count) / max}px` })),
      h("span", { class: "week-label" }, label));
  }));
}

const groupBars = (rows) => bars(rows.map((r) => ({ ...r, value: r.count })), {
  hint: (r) => `${plural(r.count, "candidature")}, ${plural(r.responses, "réponse")}, note moyenne ${decimal(r.average_score)}/100`,
});

function applicationsTable(items) {
  const headers = ["Postulé le", "Poste", "Entreprise", "Étape", "Réponse le", "Délai (jours)", "Note"];
  return h("div", { class: "table-scroll" }, h("table", { class: "data" },
    h("thead", {}, h("tr", {}, headers.map((t) => h("th", { scope: "col" }, t)))),
    h("tbody", {}, items.map((i) => h("tr", {},
      h("td", {}, numericDate(i.applied_on)), h("td", {}, i.title), h("td", {}, i.company || "Secteur public"),
      h("td", {}, APPLICATION_STATUS[i.status]), h("td", {}, numericDate(i.response_on)),
      h("td", { class: "num" }, i.response_delay ?? "—"), h("td", { class: "num" }, Math.round(i.score)))))));
}

function renderAnalysis(s, items) {
  if (!s.total) {
    $("analysis").replaceChildren(h("p", { class: "card" }, "Les indicateurs apparaîtront dès ta première candidature."));
    return;
  }
  const none = "Pas encore de réponse";
  const skills = (rows) => bars(rows.map((r) => ({ ...r, value: r.count })), {
    max: s.total, text: (r) => r.value, hint: (r) => `${r.count} candidature(s) sur ${s.total}`,
  });
  const parts = [
    h("div", { class: "kpis" },
      kpi("Candidatures", s.total, `${s.this_week} cette semaine, ${s.this_month} ce mois-ci`),
      kpi("Taux de réponse", `${s.response_rate} %`, `${plural(s.responses, "réponse")} sur ${s.total}`),
      kpi("Délai moyen de réponse", s.average_response_days === null ? "—" : plural(s.average_response_days, "jour"),
        s.responses ? `médiane ${decimal(s.median_response_days)}, de ${s.fastest_response_days} à ${s.slowest_response_days}` : none),
      kpi("Note moyenne", `${decimal(s.average_score)} /100`, "adéquation avec ton profil"),
      kpi("Entretiens", s.interviews, `${s.interview_rate} % des candidatures`),
      kpi("En attente", s.waiting, s.waiting ? `depuis ${plural(s.average_wait_days, "jour")} en moyenne` : "aucune"),
      kpi("À relancer", s.to_follow_up, `sans réponse depuis ${s.follow_up_days} jours ou plus`),
      kpi("Rapidité", s.average_days_after_publication === null ? "—" : plural(s.average_days_after_publication, "jour"),
        "entre la publication et ta candidature")),
    s.total < 10 ? h("p", { class: "muted" }, "Avec moins de 10 candidatures, les taux et moyennes varient beaucoup : à lire avec prudence.") : null,
    h("div", { class: "panels" },
      s.by_week.length > 1 ? panel("Candidatures par semaine", "Semaine commençant le lundi indiqué.", weekChart(s.by_week)) : null,
      panel("Où en sont tes candidatures", "Nombre de candidatures par étape.",
        bars(s.by_status.map((r) => ({ ...r, value: r.count })), { max: s.total, hint: (r) => `${r.count} sur ${s.total}, note moyenne ${decimal(r.average_score)}/100` })),
      panel("Note moyenne par critère", "Part des points obtenus, en moyenne, sur les postes auxquels tu as postulé.",
        bars(s.score_parts.map((r) => ({ ...r, value: r.percent })), { max: 100, text: (r) => `${r.value} %`, hint: (r) => `${decimal(r.average)} sur ${r.maximum} points` })),
      panel("Métiers", "Survole une barre pour voir les réponses et la note moyenne.", groupBars(s.by_role)),
      panel("Entreprises", "", groupBars(s.by_company)),
      s.by_source.length > 1 ? panel("Sites", "Où tu as trouvé ces offres. « IT Job Radar » : offres choisies par l'application.", groupBars(s.by_source)) : null,
      panel("Régions", "", groupBars(s.by_region)),
      panel("Contrats", "", groupBars(s.by_contract)),
      s.missing_skills.length ? panel("Compétences qui te manquent le plus", `Nombre de candidatures concernées, sur ${s.total}.`, skills(s.missing_skills)) : null,
      s.matched_skills.length ? panel("Tes compétences les plus demandées", `Nombre de candidatures concernées, sur ${s.total}.`, skills(s.matched_skills)) : null),
    panel("Toutes les candidatures", "", applicationsTable(items)),
  ];
  $("analysis").replaceChildren(...parts.filter(Boolean));
}

async function loadAnalysis() {
  try {
    const [stats, items] = await Promise.all([api("/applications/stats"), api("/applications")]);
    renderAnalysis(stats, items);
  } catch (error) {
    toast(error.message, true);
  }
}
