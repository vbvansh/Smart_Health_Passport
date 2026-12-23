// What a doctor sees after scanning the code. The secret is after '#' in the link.
import { drawBrief } from "./brief.js";
import { api, h } from "./dom.js";

const main = document.getElementById("main");
api("shared", "POST", { secret: location.hash.slice(1) }).then(
  (shared) => main.replaceChildren(drawBrief(shared), h("p", { class: "site-foot", style: "padding-top:14px" }, "The patient shared this page. It stops working within 24 hours. ", h("button", { class: "button quiet", onclick: () => print() }, "Print"))),
  (error) => main.replaceChildren(h("div", { class: "empty stack", style: "background:#fff" }, h("h2", {}, "This page is not available"), h("p", {}, error.message), h("p", {}, "Ask the patient for a new link."))));
