// Draws the one-page Doctor Brief. Used by the patient's page and by the shared link.
import { capital, day, h, unbroken } from "./dom.js";

function list(title, items, more, empty) {
  return h("section", {}, h("h3", {}, title),
    items.length ? h("ul", {}, items.map((i) => h("li", {}, h("b", {}, i.text), i.detail ? ` – ${unbroken(i.detail)}` : ""))) : h("p", { class: "soft" }, empty),
    more ? h("p", { class: "soft" }, `and ${more} more in the full passport`) : null);
}

export function drawBrief({ who, made_on, brief }) {
  const about = [who.date_of_birth && `Born ${day(who.date_of_birth)}`, who.sex !== "unknown" && capital(who.sex), who.blood_group && `Blood group ${who.blood_group}`].filter(Boolean).join("  ·  ");
  const contact = [who.emergency_contact, who.emergency_phone].filter(Boolean).join(", ");
  return h("article", { class: "brief" },
    h("div", { class: "head" },
      h("div", {}, h("h2", {}, who.full_name || "Name not given"), h("p", {}, about)),
      h("div", { class: "small", style: "text-align:right" }, h("b", {}, "Doctor brief"), h("br"), day(made_on))),
    h("p", {}, brief.summary),
    brief.alerts.length ? h("section", { class: "alerts" }, h("h3", {}, "Please check"), h("ul", {}, brief.alerts.map((a) => h("li", {}, unbroken(a)))),
      brief.more.alerts ? h("p", {}, `and ${brief.more.alerts} more`) : null) : null,
    h("div", { class: "cols" },
      h("div", { class: "part" },
        list("Allergies", brief.allergies, brief.more.allergies, "None found in the papers. Please ask the patient."),
        list("Current medicines", brief.medicines, brief.more.medicines, "None found in the papers.")),
      h("div", { class: "part" },
        list("Conditions", brief.conditions, brief.more.conditions, "None found in the papers."),
        list("Results outside their range", brief.results, brief.more.results, "None in the latest reports."),
        brief.trends.length ? list("Changes over time", brief.trends, brief.more.trends, "") : null)),
    h("p", { class: "foot" }, `Made from ${brief.papers} papers the patient uploaded. An AI read them, so please confirm important details with the patient or the original paper.`, contact ? ` Emergency contact: ${contact}.` : ""));
}
