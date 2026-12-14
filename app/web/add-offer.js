"use strict";

// Ajout d'une offre vue ailleurs : lien ou texte, vérification, puis note (utilise offers.js).

const OFFER_CONTRACTS = [...CONTRACTS, "VIE"];
const NO_READING = /(^|\.)(linkedin|lnkd|indeed|welcometothejungle|hellowork|glassdoor|cadremploi)\./i;

// step : "read" (lien et texte) puis "check" (informations à vérifier).
const addState = { step: "read", url: "", text: "", draft: null, message: null, busy: false };

const formField = (label, input, wide = false) =>
  h("label", { class: `field${wide ? " wide" : ""}` }, h("span", {}, label), input);

function localToday() {
  const now = new Date();
  return new Date(now - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

function resetOfferForm() {
  Object.assign(addState, { step: "read", url: "", text: "", draft: null, message: null, busy: false });
}

function toggleOfferForm(open) {
  $("offer-form").hidden = !open;
  $("add-offer").setAttribute("aria-expanded", String(open));
  if (open) renderOfferForm();
}

function needsText(url) {
  try {
    return NO_READING.test(new URL(url.includes("://") ? url : `https://${url}`).hostname);
  } catch {
    return false;
  }
}

async function readOffer(event) {
  event.preventDefault();
  addState.busy = true;
  addState.message = null;
  renderOfferForm();
  try {
    const result = await api("/offers/draft", json("POST", { url: addState.url.trim() || null, text: addState.text.trim() || null }));
    addState.message = result.message;
    if (!result.needs_text) {
      addState.draft = { ...result.offer, applied_on: null };
      addState.step = "check";
    }
  } catch (error) {
    addState.message = error.message;
  }
  addState.busy = false;
  renderOfferForm();
}

async function saveOffer(event) {
  event.preventDefault();
  addState.busy = true;
  addState.message = null;
  renderOfferForm();
  try {
    await saveIfDirty(); // la note doit tenir compte des dernières modifications du profil
    const offer = await api("/offers", json("POST", addState.draft));
    toast(offer.status === "applied"
      ? "Candidature enregistrée dans l'onglet « Candidatures »."
      : `Offre ajoutée : ${Math.round(offer.score)}/100.`);
    resetOfferForm();
    toggleOfferForm(false);
    await loadOffers();
    if (offer.status !== "applied") $("added-block").scrollIntoView({ behavior: "smooth" });
  } catch (error) {
    addState.message = error.message;
    addState.busy = false;
    renderOfferForm();
  }
}

function readStep() {
  const hint = h("p", { class: "notice", hidden: !needsText(addState.url) },
    "Ce site n'autorise pas la lecture automatique : colle aussi le texte de l'annonce.");
  return h("form", { onsubmit: readOffer },
    h("p", { class: "muted" }, "Le lien suffit pour beaucoup de sites d'entreprises. Pour LinkedIn, Indeed, Welcome to the Jungle et HelloWork, colle aussi le texte de l'annonce."),
    formField("Lien de l'offre", h("input", {
      type: "text", inputMode: "url", value: addState.url, placeholder: "https://…", disabled: addState.busy,
      oninput: (e) => { addState.url = e.target.value; hint.hidden = !needsText(addState.url); },
    })),
    hint,
    formField("Texte de l'annonce (si le lien ne suffit pas)", h("textarea", {
      rows: 6, value: addState.text, disabled: addState.busy, oninput: (e) => { addState.text = e.target.value; },
    })),
    addState.message ? h("p", { class: "notice error", role: "alert" }, addState.message) : null,
    h("div", { class: "offer-actions" },
      h("button", { class: "primary", type: "submit", disabled: addState.busy }, addState.busy ? "Lecture en cours… (jusqu'à 30 secondes)" : "Lire l'annonce"),
      h("button", { type: "button", disabled: addState.busy, onclick: () => { resetOfferForm(); toggleOfferForm(false); } }, "Annuler")));
}

function checkStep() {
  const { draft, busy } = addState;
  const text = (name, label, attrs = {}) => formField(label, h("input", {
    type: "text", value: draft[name] || "", disabled: busy, ...attrs,
    oninput: (e) => { draft[name] = e.target.value || null; },
  }));
  return h("form", { onsubmit: saveOffer },
    h("p", { class: "muted" }, "Vérifie les informations : elles servent à calculer la note. Laisse vide ce que l'annonce ne dit pas."),
    h("div", { class: "grid" },
      formField("Intitulé du poste", h("input", {
        type: "text", value: draft.title, required: true, disabled: busy, oninput: (e) => { draft.title = e.target.value; },
      }), true),
      text("company", "Entreprise"),
      text("location", "Lieu"),
      formField("Contrat", h("select", { disabled: busy, onchange: (e) => { draft.contract = e.target.value || null; } },
        h("option", { value: "" }, "Non précisé"),
        OFFER_CONTRACTS.map((name) => h("option", { value: name, selected: name === draft.contract }, name)))),
      text("salary", "Salaire"),
      text("published_on", "Date de publication", { type: "date" }),
      text("applied_on", "Déjà postulé ? Date d'envoi", { type: "date", max: localToday() }),
      text("url", "Lien de l'offre"),
      formField("Texte de l'annonce", h("textarea", {
        rows: 10, value: draft.description, required: true, disabled: busy, oninput: (e) => { draft.description = e.target.value; },
      }), true)),
    addState.message ? h("p", { class: "notice error", role: "alert" }, addState.message) : null,
    h("div", { class: "offer-actions" },
      h("button", { class: "primary", type: "submit", disabled: busy }, busy ? "Enregistrement…" : "Enregistrer et noter"),
      h("button", { type: "button", disabled: busy, onclick: () => { addState.step = "read"; addState.message = null; renderOfferForm(); } }, "Retour")));
}

function renderOfferForm() {
  $("offer-form").replaceChildren(
    h("h2", {}, addState.step === "read" ? "Ajouter une offre" : "Vérifier l'offre"),
    addState.step === "read" ? readStep() : checkStep());
}

$("add-offer").addEventListener("click", () => toggleOfferForm($("offer-form").hidden));
