"use strict";

// Onglet « Offres du jour » (utilise h, api, json, toast et $ de app.js).

const REMOTE = { full: "télétravail complet", hybrid: "télétravail partiel", on_site: "sur site" };
const STATUS = [["interested", "Ça m'intéresse"], ["applied", "J'ai postulé"], ["rejected", "Pas pour moi"], ["error", "Erreur"]];
const STATUS_HELP = { error: "Le lien ne mène pas à cette offre : elle est retirée et remplacée" };
const REASONS = ["Métier", "Lieu", "Niveau demandé", "Technologies", "Entreprise", "Salaire", "Autre"];

const offersState = { data: null, timer: null, asking: null };

function showView(name) {
  for (const view of ["offers", "applications", "analysis", "profile"]) $(`view-${view}`).hidden = view !== name;
  $("progress").hidden = name !== "profile" || !state.profile;
  for (const tab of $("tabs").children) {
    if (tab.dataset.view === name) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
}

const shortDate = (value) => new Date(value).toLocaleDateString("fr-FR", { day: "numeric", month: "long" });

const sourceText = (site) => (site === "Autre" ? "ajoutée par toi" : `vue sur ${site}`);

// Les liens viennent des sites carrière : seuls http(s) sont rendus cliquables.
const safeUrl = (url) => (/^https?:\/\//i.test(url || "") ? url : null);

async function decide(offer, status, reason = null) {
  try {
    const updated = await api(`/offers/${offer.id}`, json("PUT", { status, reason }));
    if (status === "applied") {
      // L'offre quitte les propositions : elle est suivie dans l'onglet « Candidatures ».
      toast("Candidature enregistrée dans l'onglet « Candidatures ».");
      await loadOffers();
      return;
    }
    if (status === "error" || offer.status === "error") {
      const before = new Set(offersState.data.offers.map((o) => o.id));
      await loadOffers();
      if (status !== "error") return;
      const replaced = offersState.data.offers.some((o) => !before.has(o.id));
      toast(`Offre retirée, elle ne sera plus proposée.${replaced ? " Une autre la remplace." : ""}`);
      return;
    }
    Object.assign(offer, updated);
    offersState.asking = status === "rejected" && !reason ? offer.id : null;
    renderOffers();
  } catch (error) {
    toast(error.message, true);
  }
}

function offerCard(offer) {
  const place = offer.location || offer.region || "Lieu non précisé";
  const region = offer.region && offer.location && !offer.location.includes(offer.region) ? ` (${offer.region})` : "";
  const experience = offer.experience_required === null ? null
    : offer.experience_required === 0 ? "débutant accepté"
      : `${offer.experience_required} an${offer.experience_required > 1 ? "s" : ""} d'expérience`;
  const meta = [place + region, offer.contract, REMOTE[offer.remote], experience, offer.salary,
    offer.published_at ? `publiée le ${shortDate(offer.published_at)}` : null,
    offer.manual ? sourceText(offer.source_label) : null].filter(Boolean).join(" · ");
  const row = (label, content) => [h("dt", {}, label), h("dd", {}, content)];
  const url = safeUrl(offer.url);
  return h("article", { class: `card offer ${offer.status}` },
    h("div", { class: "offer-head" },
      h("div", {},
        h("h3", {}, offer.title),
        h("div", {}, offer.company || "Secteur public"),
        h("p", { class: "muted offer-meta" }, meta)),
      h("div", { class: `score${offer.score >= 75 ? " high" : ""}` }, Math.round(offer.score), h("small", {}, " /100"))),
    h("dl", {},
      offer.matched_skills.length ? row("Tu as", offer.matched_skills.join(", ")) : null,
      offer.missing_skills.length ? row("Il te manque", offer.missing_skills.join(", ")) : null,
      offer.warnings.length ? row("À vérifier", offer.warnings.join(" · ")) : null,
      row("Détail", offer.parts.map((p) => `${p.label} ${Math.round(p.points)}/${p.maximum}`).join(" · "))),
    h("div", { class: "offer-actions" },
      url ? h("a", { class: "button", href: url, target: "_blank", rel: "noopener noreferrer" }, "Voir l'offre") : null,
      STATUS.map(([status, label]) => h("button", {
        "aria-pressed": String(offer.status === status),
        title: STATUS_HELP[status],
        // Un second clic annule la réponse.
        onclick: () => decide(offer, offer.status === status ? "new" : status),
      }, label)),
      offer.rejection_reason ? h("span", { class: "muted" }, `Raison : ${offer.rejection_reason}`) : null),
    offersState.asking === offer.id ? h("div", { class: "reasons" },
      h("span", { class: "muted" }, "Pourquoi ?"),
      REASONS.map((reason) => h("button", { onclick: () => decide(offer, "rejected", reason) }, reason))) : null);
}

function renderHistory() {
  const { history } = offersState.data;
  const filter = $("history-filter").value;
  const shown = history.filter((o) => !filter || o.status === filter);
  $("history-block").hidden = !history.length;
  const nodes = [];
  let day = null;
  for (const offer of shown) {
    if (offer.proposed_on !== day) {
      day = offer.proposed_on;
      nodes.push(h("h3", { style: "margin:16px 0 8px" }, shortDate(`${day}T12:00`)));
    }
    nodes.push(offerCard(offer));
  }
  $("history").replaceChildren(...(nodes.length ? nodes : [h("p", { class: "muted" }, "Aucune offre avec cette réponse.")]));
}

function renderOffers() {
  const { offers, run, today, last_collected_at: collected, applied_today: applied } = offersState.data;
  $("offers-title").textContent = `Offres du ${shortDate(`${today}T12:00`)}`;
  $("offers-info").textContent = collected
    ? `Dernière nouvelle offre collectée le ${shortDate(collected)}.` : "Aucune offre collectée pour le moment.";
  $("run-offers").disabled = run.running;
  $("run-offers").textContent = run.running ? "Recherche en cours…"
    : offers.length || applied ? "Relancer la recherche" : "Chercher mes offres du jour";

  const status = $("run-status");
  const failed = run.failed_sources.length ? ` Sites injoignables : ${run.failed_sources.join(", ")}.` : "";
  status.className = run.error ? "notice error" : "notice";
  status.textContent = run.error
    || (run.running ? `${run.step}… Cela prend quelques minutes.`
      : run.new_jobs !== null ? `${run.new_jobs} nouvelle${run.new_jobs > 1 ? "s" : ""} offre${run.new_jobs > 1 ? "s" : ""} IT collectée${run.new_jobs > 1 ? "s" : ""}.${failed}` : "");
  status.hidden = !status.textContent;

  const empty = run.running ? null : applied
    ? "Tu as postulé à toutes les offres du jour. Retrouve-les dans l'onglet « Candidatures »." : run.new_jobs !== null
    ? "Aucune offre assez proche de ton profil aujourd'hui. Tu peux élargir tes postes visés ou tes lieux dans ton profil."
    : "Lance la recherche pour obtenir jusqu'à 5 offres choisies selon ton profil.";
  $("offers").replaceChildren(...(offers.length ? offers.map(offerCard) : empty ? [h("p", { class: "card" }, empty)] : []));
  const { added } = offersState.data;
  $("added-block").hidden = !added.length;
  $("added").replaceChildren(...added.map(offerCard));
  renderHistory();
}

async function loadOffers() {
  clearTimeout(offersState.timer);
  try {
    offersState.data = await api("/offers");
    renderOffers();
    if (offersState.data.run.running) offersState.timer = setTimeout(loadOffers, 3000);
  } catch (error) {
    toast(error.message, true);
  }
}

$("run-offers").addEventListener("click", async () => {
  $("run-offers").disabled = true;
  try {
    await saveIfDirty();
    await api("/offers/run", { method: "POST" });
  } catch (error) {
    toast(error.message, true);
  }
  loadOffers();
});
$("history-filter").addEventListener("change", renderHistory);
for (const tab of $("tabs").children) {
  tab.addEventListener("click", () => {
    showView(tab.dataset.view);
    ({ offers: loadOffers, applications: loadApplications, analysis: loadAnalysis })[tab.dataset.view]?.();
  });
}

// Au démarrage : les offres si un profil existe, sinon l'import du CV.
profileLoaded.then(() => {
  if (state.loadFailed) {
    $("load-error").hidden = false;
    return;
  }
  showView(state.profile ? "offers" : "profile");
  if (state.profile) loadOffers();
});
