// The patient's page: a start screen, and a workspace with one tab per question.
import { drawBrief } from "./brief.js";
import { drawTrend } from "./chart.js";
import { api, capital, day, h, svg, toast, unbroken } from "./dom.js";

const main = document.getElementById("main");
const whoBox = document.getElementById("who");
const proof = document.getElementById("proof");
let data = null; // The latest answer from the server.
let job = { state: "idle" };
let language = "en";

const TABS = [
  ["check", "Check first"], ["passport", "Passport"], ["trends", "Trends"], ["explain", "In plain words"],
  ["doctor", "For the doctor"], ["form", "Fill a clinic form"], ["papers", "Papers"],
];
const TYPES = {
  prescription: "Prescription", lab_report: "Lab report", pill_bottle: "Medicine label", clinical_note: "Doctor's note",
  discharge_summary: "Hospital summary", patient_note: "Your note", other: "Other paper",
};
const CLINICS = { sunrise: "Sunrise Clinic, India (one page)", riverside: "Riverside Family Medicine, US (four pages)" };

const tab = () => (TABS.some(([id]) => id === location.hash.slice(1)) ? location.hash.slice(1) : "check");
const paperOf = (id) => data.passport.documents.find((d) => d.upload_id === id);
const openIssues = () => data.passport.flagged_issues.filter((i) => !i.resolved);
const recordOf = (id) => ["medications", "allergies", "lab_results", "conditions"].flatMap((k) => data.passport[k]).find((r) => r.id === id);
const howTaken = (m) => unbroken([m.dose, m.frequency, m.instructions].filter(Boolean).join(", ")) || "The paper does not say how to take it";

// Runs something, shows its error if it fails, and keeps the button from being pressed twice.
async function attempt(button, work) {
  if (button) button.disabled = true;
  try {
    return await work();
  } catch (error) {
    toast(error.message, true);
  } finally {
    if (button) button.disabled = false;
  }
}

function update(fresh) {
  data = fresh;
  draw();
}

// --- The original paper behind a fact -------------------------------------------

const clipIcon = () => svg("svg", { viewBox: "0 0 14 14", fill: "none", stroke: "currentColor", "stroke-width": "1.6", "aria-hidden": "true" }, svg("path", { d: "M4.500 7.500 8 4a1.700 1.700 0 0 1 2.400 2.400L6 10.800a2.900 2.900 0 0 1-4.100-4.100L6.300 2.300" }));

function clips(record) {
  const seen = new Set();
  return h("div", { class: "clips" }, record.sources.filter((s) => !seen.has(s.upload_id + s.page_or_section) && seen.add(s.upload_id + s.page_or_section)).slice(0, 3).map((s) => {
    const paper = paperOf(s.upload_id);
    const text = `${TYPES[paper?.document_type] ?? "Paper"}${paper?.document_date ? `, ${day(paper.document_date)}` : ""}`;
    return h("button", { class: "clip", title: `Show the original: ${paper?.file_name ?? ""}`, onclick: () => showPaper(s.upload_id, s) }, clipIcon(), h("span", {}, text));
  }));
}

async function showPaper(id, source) {
  const paper = paperOf(id) ?? data.unread.map((u) => ({ ...u, upload_id: u.id })).find((u) => u.upload_id === id);
  const page = Number(source?.page_or_section?.match(/\d+/)?.[0] ?? 1);
  const original = h("div", { class: "original" }, h("p", { style: "color:#fff" }, "Loading the original…"));
  const checked = { true: "This wording was found in the document's own text.", false: "We could not find this exact wording in the document. Please check it yourself." }[source?.quote_found];
  proof.replaceChildren(h("div", { class: "proof" },
    h("aside", {},
      h("h2", { style: "font-size:1.3rem" }, TYPES[paper.document_type] ?? "Paper"),
      h("p", { class: "soft small", style: "overflow-wrap:anywhere" }, [paper.file_name, paper.document_date && day(paper.document_date), paper.doctor, paper.facility].filter(Boolean).join(" · ")),
      source?.raw_quote ? h("div", { class: "stack" }, h("p", {}, "This is what was read from the paper:"), h("blockquote", {}, source.raw_quote), checked ? h("p", { class: "small soft" }, checked) : null) : null,
      source?.page_or_section ? h("p", { class: "small" }, `On ${source.page_or_section}`) : null,
      h("button", { class: "button", style: "justify-self:start", onclick: () => proof.close(), autofocus: true }, "Close")),
    original));
  proof.showModal();
  try {
    const answer = await fetch(`/api/papers/${id}/pages/${page}`);
    if (!answer.ok) throw new Error();
    if (answer.headers.get("content-type").startsWith("image/")) {
      original.replaceChildren(h("img", { src: URL.createObjectURL(await answer.blob()), alt: `The original paper: ${paper.file_name}` }));
    } else {
      const text = await answer.text(), quote = source?.raw_quote, at = quote ? text.indexOf(quote) : -1;
      original.replaceChildren(h("pre", {}, at < 0 ? text : [text.slice(0, at), h("mark", {}, quote), text.slice(at + quote.length)]));
    }
  } catch {
    original.replaceChildren(h("p", { style: "color:#fff" }, "The original could not be opened."));
  }
}
proof.addEventListener("click", (e) => e.target === proof && proof.close());

// --- Adding papers ------------------------------------------------------------------

async function sendFiles(files) {
  const list = [...files];
  if (!list.length) return;
  let sent = 0;
  const problems = [];
  toast(`Adding ${list.length} ${list.length === 1 ? "paper" : "papers"}…`);
  await Promise.all([0, 1, 2].map(async () => {
    for (let file; (file = list.shift()); ) {
      const form = new FormData();
      form.append("file", file);
      await api("papers", "POST", form).then(() => sent++).catch((e) => problems.push(`${file.name}: ${e.message}`));
    }
  }));
  if (problems.length) toast(problems.slice(0, 3).join("  "), true);
  if (sent) await readPapers();
}

async function readPapers() {
  try {
    job = await api("read", "POST");
  } catch (error) {
    toast(error.message, true);
  }
  update(await api("passport"));
  while (job.state === "reading") {
    await new Promise((done) => setTimeout(done, 1200));
    const before = job.done;
    job = await api("read").catch(() => job);
    if (job.done !== before || job.state !== "reading") update(await api("passport"));
  }
  if (job.state === "failed") toast(job.message, true);
  else if (job.state === "done" && job.total) toast(`Finished reading ${job.total} ${job.total === 1 ? "page" : "pages"}.`);
}

function dropBox(compact = false) {
  const picker = h("input", { type: "file", multiple: true, hidden: true, accept: "image/jpeg,image/png,image/webp,application/pdf,text/plain,audio/*", onchange: () => sendFiles(picker.files) });
  const box = h("div", { class: "choice drop" },
    h("h3", {}, compact ? "Add more papers" : "Use your own papers"),
    h("p", { class: "small" }, "Photos, PDFs, text files or voice notes. Drop them here, up to 10 MB each."),
    h("div", { class: "row" }, h("button", { class: "button", onclick: () => picker.click() }, "Choose files"), picker,
      h("button", { class: "button quiet", onclick: writeNote }, "Write a note"), recordButton()));
  box.addEventListener("dragover", (e) => { e.preventDefault(); box.classList.add("over"); });
  box.addEventListener("dragleave", () => box.classList.remove("over"));
  box.addEventListener("drop", (e) => { e.preventDefault(); box.classList.remove("over"); sendFiles(e.dataTransfer.files); });
  return box;
}

function writeNote() {
  const text = h("textarea", { class: "free", rows: 7, maxlength: 8000, "aria-label": "Your note", placeholder: "For example: I am allergic to penicillin. I got a rash in 2015." });
  proof.replaceChildren(h("div", { style: "padding:26px", class: "stack" }, h("h2", {}, "Write a note"),
    h("p", {}, "Add anything your papers do not say: allergies, operations, what you feel."), text,
    h("div", { class: "row" }, h("button", { class: "button", onclick: (e) => attempt(e.target, async () => { await api("notes", "POST", { text: text.value }); proof.close(); await readPapers(); }) }, "Add note"),
      h("button", { class: "button plain", onclick: () => proof.close() }, "Cancel"))));
  proof.showModal();
  text.focus();
}

function recordButton() {
  if (!navigator.mediaDevices || !window.MediaRecorder) return null;
  const kind = ["audio/webm", "audio/mp4"].find((k) => MediaRecorder.isTypeSupported(k));
  if (!kind) return null;
  let recorder = null;
  const button = h("button", { class: "button quiet", onclick: async () => {
    if (recorder) return recorder.stop();
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const parts = [];
      recorder = new MediaRecorder(stream, { mimeType: kind });
      recorder.ondataavailable = (e) => parts.push(e.data);
      recorder.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        recorder = null;
        button.textContent = "Record voice";
        sendFiles([new File(parts, kind === "audio/webm" ? "Voice note.webm" : "Voice note.m4a", { type: kind })]);
      };
      recorder.start();
      button.textContent = "Stop and add";
      setTimeout(() => recorder?.stop(), 120000);
    } catch {
      toast("The microphone is not available. Allow it in your browser, or write a note instead.", true);
    }
  } }, "Record voice");
  return button;
}

// --- Start page ------------------------------------------------------------------------

const openSample = (name) => (e) => attempt(e.currentTarget, async () => { location.hash = "check"; update(await api(`samples/${name}`, "POST")); scrollTo(0, 0); });

function startPage() {
  const sample = (name, title, about) => h("section", { class: "choice" }, h("h3", {}, title), h("p", { class: "small" }, about), h("button", { class: "button", onclick: openSample(name) }, "Open this folder"));
  return [
    h("section", { class: "start" },
      h("div", {}, h("h1", {}, "All your medical papers, in one passport."),
        h("p", { class: "lead" }, "Add prescriptions, lab reports, medicine labels and notes. The passport sorts them, points out what to check, and shows the original paper behind every fact."),
        h("button", { class: "button", onclick: openSample("meera") }, "Open a sample folder")),
      h("div", { class: "folder", "aria-hidden": "true" }, [1, 2, 3, 4, 5].map((n) => h("img", { src: `img/paper-${n}.webp`, alt: "" })), h("div", { class: "sleeve" }),
        h("div", { class: "tag" }, "10 papers, 4 doctors, ", h("b", {}, "one missed allergy")))),
    h("div", { class: "choices" },
      sample("meera", "Meera, 54, Bengaluru", "Diabetes and blood pressure. Her dentist prescribed an antibiotic without knowing about her allergy."),
      sample("daniel", "Daniel, 65, Madison", "Just out of hospital. Two papers give different doses, and one says he has no allergies."),
      dropBox()),
    h("p", { class: "note small" }, h("b", {}, "Before you add real papers: "), "this is a public demo. Papers are sent to OpenAI to be read, and everything is deleted from this website within 24 hours. The two sample patients are made up."),
  ];
}

// --- Check first -------------------------------------------------------------------------

const KIND = { allergy_risk: "Allergy danger", dose_conflict: "Which dose is right?", duplicate: "Possible double dose", missing_info: "Something is missing", identity_mismatch: "Is this paper yours?", unclear_reading: "Hard to read", other: "Papers disagree" };

function issueCard(issue) {
  const settle = (body, note) => (e) => attempt(e.currentTarget, async () => { update(await api(`issues/${issue.id}`, "PUT", { note, ...body })); toast("Saved in your passport."); });
  const records = issue.related_records.map(recordOf).filter(Boolean);
  const papers = issue.related_records.map(paperOf).filter(Boolean);
  const proofRow = h("div", { class: "row" }, records.map(clips), papers.map((p) => h("button", { class: "clip", onclick: () => showPaper(p.upload_id) }, clipIcon(), h("span", {}, p.file_name))));
  if (issue.resolved) {
    return h("li", { class: "issue done" }, h("p", { class: "kind" }, `Checked${issue.resolution_note ? `: ${issue.resolution_note}` : ""}`), h("p", {}, issue.message),
      h("div", {}, h("button", { class: "button plain", onclick: (e) => attempt(e.currentTarget, async () => update(await api(`issues/${issue.id}`, "DELETE"))) }, "Undo")));
  }
  let action;
  if (issue.issue_type === "dose_conflict" || issue.issue_type === "duplicate") {
    let chosen = null;
    const save = h("button", { class: "button", disabled: true, onclick: (e) => settle({ keep: chosen.id }, `I take ${chosen.name}${chosen.dose ? `, ${chosen.dose}` : ""}`)(e) }, "Save my answer");
    action = [h("div", { class: "pick", role: "radiogroup", "aria-label": "Which one do you take?" }, records.map((m) => h("label", {},
      h("input", { type: "radio", name: issue.id, onchange: () => { chosen = m; save.disabled = false; } }), h("span", {}, h("b", {}, `I take ${m.name}`), h("br"), h("span", { class: "small" }, `${howTaken(m)} (${m.recorded_date ? day(m.recorded_date) : "no date"})`))))),
      h("div", { class: "row" }, save, h("button", { class: "button plain", onclick: settle({}, issue.issue_type === "duplicate" ? "I take both, and my doctor knows" : "I asked my doctor") }, issue.issue_type === "duplicate" ? "I take both, and my doctor knows" : "I asked my doctor, keep both"))];
  } else if (issue.issue_type === "identity_mismatch") {
    action = h("div", { class: "row" }, h("button", { class: "button", onclick: settle({}, "This paper is mine") }, "This paper is mine"),
      h("button", { class: "button quiet", onclick: (e) => attempt(e.currentTarget, async () => update(await api(`papers/${issue.related_records[0]}`, "DELETE"))) }, "Remove this paper"));
  } else action = h("div", {}, h("button", { class: "button quiet", onclick: settle({}, issue.issue_type === "allergy_risk" ? "I asked a doctor or pharmacist" : "") }, issue.issue_type === "allergy_risk" ? "I asked a doctor or pharmacist" : "Mark as checked"));
  return h("li", { class: `issue ${issue.severity}` }, h("p", { class: "kind" }, KIND[issue.issue_type]), h("p", {}, unbroken(issue.message)), proofRow, action);
}

function checkView() {
  const open = openIssues(), done = data.passport.flagged_issues.filter((i) => i.resolved);
  return [
    h("header", {}, h("h2", {}, open.length ? `${open.length} ${open.length === 1 ? "thing" : "things"} to check` : "Nothing left to check"),
      h("p", { class: "soft" }, open.length ? "The papers do not agree here, or something is missing. The passport never picks an answer for you." : "The papers agree with each other. New papers are checked as you add them.")),
    h("ul", { class: "stack" }, open.map(issueCard)),
    done.length ? h("details", {}, h("summary", {}, `Already checked (${done.length})`), h("ul", { class: "stack", style: "margin-top:10px" }, done.map(issueCard))) : null,
  ];
}

// --- Passport -------------------------------------------------------------------------------

const fact = (name, detail, record, pill) => h("li", { class: "fact" },
  h("div", {}, h("div", { class: "row", style: "gap:4px 9px" }, h("span", { class: "name" }, name), pill, record.confidence === "low" ? h("span", { class: "pill low" }, "Hard to read") : null), detail ? h("p", { class: "small soft" }, detail) : null), clips(record));

function passportView() {
  const p = data.passport, current = new Set(data.current_medicine_ids);
  const medicine = (m) => fact(m.name, [m.generic_name && m.generic_name.toLowerCase() !== m.name.toLowerCase() && `${m.generic_name}${m.generic_is_printed ? "" : " (ingredient looked up, not printed)"}`, howTaken(m), m.duration].filter(Boolean).join(" · "), m, openIssues().some((i) => i.related_records.includes(m.id) && i.severity !== "info") ? h("span", { class: "pill low" }, "Check first") : null);
  const now = p.medications.filter((m) => current.has(m.id)), before = p.medications.filter((m) => !current.has(m.id));
  const newest = new Map();
  for (const r of p.lab_results) { const key = `${r.test_name}|${r.specimen ?? ""}`.toLowerCase(); if (!newest.has(key)) newest.set(key, r); }
  const results = [...newest.values()].sort((a, b) => (b.flag === "high" || b.flag === "low") - (a.flag === "high" || a.flag === "low"));
  const result = (r) => fact(`${r.test_name}: ${r.value} ${r.unit ?? ""}`, [r.reference_range && `Normal range ${r.reference_range}`, day(r.test_date)].filter(Boolean).join(" · "), r, r.flag === "unknown" ? null : h("span", { class: `pill ${r.flag === "normal" ? "ok" : r.flag}` }, r.flag === "normal" ? "In range" : capital(r.flag)));
  const history = p.conditions.filter((c) => c.kind === "history" || c.status === "resolved"), diagnoses = p.conditions.filter((c) => c.kind !== "history" && c.status !== "resolved");
  const list = (items, draw, empty) => (items.length ? h("ul", { class: "facts" }, items.map(draw)) : h("p", { class: "soft" }, empty));
  const who = p.profile;
  return [
    h("header", {}, h("h2", {}, who.full_name || "Your passport"), h("p", { class: "soft" }, "Press a paper clip to see the original paper behind a fact.")),
    h("div", { class: "block" }, h("dl", { class: "id" }, [["Date of birth", who.date_of_birth && day(who.date_of_birth)], ["Sex", who.sex !== "unknown" && capital(who.sex)], ["Blood group", who.blood_group], ["Phone", who.phone], ["Address", who.address], ["Emergency contact", [who.emergency_contact, who.emergency_phone].filter(Boolean).join(", ")]].map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v || "Not found")))),
      h("div", {}, h("button", { class: "button plain", onclick: editProfile }, "Correct or add details"))),
    h("section", { class: `block ${p.allergies.length ? "allergy" : ""}` }, h("h3", {}, "Allergies"), list(p.allergies, (a) => fact(capital(a.substance), [a.reaction, a.severity !== "unknown" && a.severity].filter(Boolean).join(" · "), a), "No allergy was found in the papers. If you have one, add a note.")),
    h("section", { class: "block" }, h("h3", {}, "Current medicines"), list(now, medicine, "No current medicines were found."),
      before.length ? h("details", {}, h("summary", {}, `Stopped or finished (${before.length})`), h("ul", { class: "facts" }, before.map(medicine))) : null),
    h("div", { class: "two" },
      h("section", { class: "block" }, h("h3", {}, "Conditions and symptoms"), list(diagnoses, (c) => fact(c.name, [capital(c.kind), c.status !== "unknown" && c.status, c.notes].filter(Boolean).join(" · "), c), "None were found.")),
      h("section", { class: "block" }, h("h3", {}, "Past and family history"), list(history, (c) => fact(c.name, c.notes, c), "None was found."))),
    h("section", { class: "block" }, h("h3", {}, "Latest results"), list(results.slice(0, 12), result, "No results were found."),
      results.length > 12 ? h("details", {}, h("summary", {}, `${results.length - 12} more results`), h("ul", { class: "facts" }, results.slice(12).map(result))) : null),
  ];
}

function editProfile() {
  const now = data.passport.profile;
  const boxes = {};
  const field = (key, label, extra = {}) => h("label", { class: "field" }, label, (boxes[key] = h("input", { value: now[key] ?? "", maxlength: 300, ...extra })));
  boxes.sex = h("select", {}, ["unknown", "female", "male", "other"].map((s) => h("option", { value: s, selected: s === now.sex }, s === "unknown" ? "Not given" : capital(s))));
  proof.replaceChildren(h("div", { style: "padding:26px", class: "stack" }, h("h2", {}, "Your details"), h("p", { class: "soft" }, "What you type here wins over what the papers say."),
    h("div", { class: "grid" }, field("full_name", "Full name"), field("date_of_birth", "Date of birth", { type: "date" }), h("label", { class: "field" }, "Sex", boxes.sex), field("blood_group", "Blood group"), field("phone", "Phone", { type: "tel" }), field("email", "Email", { type: "email" }), field("address", "Address"), field("emergency_contact", "Emergency contact and relation"), field("emergency_phone", "Emergency phone", { type: "tel" })),
    h("div", { class: "row" }, h("button", { class: "button", onclick: (e) => attempt(e.target, async () => {
      const typed = { ...data.typed };
      for (const [key, box] of Object.entries(boxes)) if (box.value !== (now[key] ?? "")) typed[key] = box.value || null;
      typed.sex ??= "unknown";
      update(await api("profile", "PUT", typed));
      proof.close();
      toast("Details saved.");
    }) }, "Save details"), h("button", { class: "button plain", onclick: () => proof.close() }, "Cancel"))));
  proof.showModal();
}

// --- Trends, plain words, doctor --------------------------------------------------------------

function trendsView() {
  const trends = data.passport.trends;
  return [h("header", {}, h("h2", {}, "How your results changed"), h("p", { class: "soft" }, "Only tests measured on at least two different days are shown here.")),
    trends.length ? h("div", { class: "charts" }, trends.map(drawTrend)) : h("p", { class: "empty" }, "No test was measured twice yet. Add an older or newer lab report to see a trend.")];
}

function loading(work, draw, text) {
  const box = h("div", { class: "stack" }, h("p", { class: "soft", role: "status" }, text));
  work().then((answer) => box.replaceChildren(...[draw(answer)].flat())).catch((error) => box.replaceChildren(h("p", { class: "empty" }, error.message)));
  return box;
}

function explainView() {
  const names = { en: "English", hi: "हिन्दी", bn: "বাংলা", ta: "தமிழ்", te: "తెలుగు", mr: "मराठी", es: "Español" };
  const choices = data.is_sample ? ["en", "hi"] : Object.keys(names);
  if (!choices.includes(language)) language = "en";
  const pick = h("select", { class: "pickone", onchange: () => { language = pick.value; draw(); } }, choices.map((c) => h("option", { value: c, selected: c === language }, names[c])));
  const items = (title, list) => (list.length ? h("section", { class: "block" }, h("h3", {}, title), h("ul", { class: "facts" }, list.map((i) => h("li", { class: "fact" }, h("div", {}, h("span", { class: "name" }, i.title), h("p", {}, i.explanation)))))) : null);
  return [h("header", {}, h("h2", {}, "In plain words"), h("label", { class: "row" }, "Language", pick)),
    loading(() => api(`explanation/${language}`), (t) => h("div", { class: "stack", lang: language, style: "gap:26px" }, h("p", { style: "font-size:1.15rem" }, t.overview), items("Your medicines", t.medicines), items("Your results", t.results),
      h("section", { class: "block" }, h("h3", {}, "Questions for your doctor"), h("ul", { class: "facts" }, t.questions_for_doctor.map((q) => h("li", { class: "fact" }, q)))),
      h("p", { class: "small soft" }, "An AI wrote this from your passport. Numbers and medicine names are checked against your papers, but it can still be wrong.")), "Writing the explanation…")];
}

function doctorView() {
  const shareBox = h("div", { class: "share" }, h("div", { class: "stack" }, h("h3", {}, "Share it with your doctor"), h("p", {}, "This makes a link and a code the doctor can scan. They see only this page, not your papers. It stops working after 24 hours."),
    h("div", { class: "row" }, h("button", { class: "button", onclick: (e) => attempt(e.currentTarget, share) }, "Make a link"), h("button", { class: "button quiet", onclick: () => print() }, "Print or save as PDF"))));
  async function share() {
    const made = await api("share", "POST");
    shareBox.replaceChildren(h("img", { src: made.qr, alt: "Code that opens the shared brief" }), h("div", { class: "stack" }, h("h3", {}, "Ready to scan"), h("a", { href: made.link, target: "_blank", rel: "noreferrer", style: "overflow-wrap:anywhere" }, made.link),
      h("div", { class: "row" }, h("button", { class: "button", onclick: () => navigator.clipboard.writeText(made.link).then(() => toast("Link copied."), () => toast("Copying is blocked here. Select the link and copy it.", true)) }, "Copy link"),
        h("button", { class: "button quiet", onclick: (e) => attempt(e.currentTarget, async () => { await api("share", "DELETE"); toast("The link no longer works."); draw(); }) }, "Switch the link off"), h("button", { class: "button plain", onclick: () => print() }, "Print"))));
  }
  return [h("header", {}, h("h2", {}, "One page for the doctor"), h("p", { class: "soft" }, "The most important facts, short enough to read before you sit down.")), shareBox, loading(() => api("brief"), drawBrief, "Preparing the page…")];
}

// --- Filling a clinic form ------------------------------------------------------------------------

function formView() {
  const pick = h("select", { class: "pickone", onchange: () => { frame.src = `clinics/${pick.value}.html`; list.replaceChildren(); } }, Object.entries(CLINICS).map(([id, name]) => h("option", { value: id, selected: id === "sunrise" && data.passport.profile.phone?.startsWith("+91") ? true : id === "riverside" && !data.passport.profile.phone?.startsWith("+91") }, name)));
  const frame = h("iframe", { src: `clinics/${pick.value}.html`, title: "Demo clinic form" });
  const list = h("ul", { class: "answers", "aria-live": "polite" });
  const STATUS = { filled: ["ok", "Filled"], check: ["low", "Check"], yours: ["", "For you"], missing: ["", "Empty"] };
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const pause = (ms) => new Promise((done) => setTimeout(done, calm ? 0 : ms));

  async function fill() {
    list.replaceChildren();
    const doc = frame.contentDocument, tools = window.FormTools;
    for (let page = 0; page < 8; page++) {
      const fields = tools.readFields(doc);
      const answers = fields.length ? await api("form-answers", "POST", { fields }) : [];
      for (const answer of answers) {
        const box = tools.typeInto(doc, answer);
        const status = answer.status !== "yours" && answer.value != null && !box ? "missing" : answer.status;
        if (box) {
          // Scroll inside the form only; the page around it stays still.
          const middle = box.getBoundingClientRect().top + frame.contentWindow.scrollY - frame.clientHeight / 2;
          frame.contentWindow.scrollTo({ top: middle, behavior: calm ? "auto" : "smooth" });
          box.style.boxShadow = status === "check" ? "0 0 0 3px #d98a1c" : "0 0 0 3px #17694a";
          await pause(130);
        }
        const [look, word] = STATUS[status];
        list.append(h("li", {}, h("div", { class: "row", style: "gap:8px" }, h("b", {}, answer.label), h("span", { class: `pill ${look}` }, word)), h("span", { class: "small soft" }, status === "missing" && answer.value != null ? "Please choose this yourself." : answer.reason)));
      }
      const next = tools.nextButton(doc);
      if (!next) break;
      await pause(700);
      next.click();
      await pause(250);
    }
    toast("Done. Check every box, then sign it yourself.");
  }
  return [h("header", {}, h("h2", {}, "Fill a clinic form"), h("p", { class: "soft" }, "Answers are copied from your passport. Signatures, consent and the reason for your visit are always left to you, and the form is never sent.")),
    h("div", { class: "row" }, h("label", { class: "row" }, "Clinic", pick), h("button", { class: "button", onclick: (e) => attempt(e.currentTarget, fill) }, "Fill it for me")),
    h("div", { class: "filler" }, frame, h("section", { class: "block" }, h("h3", {}, "What was filled in"), list, h("p", { class: "soft small" }, "Both clinics are made up.")))];
}

// --- Papers -----------------------------------------------------------------------------------------

function papersView() {
  const papers = [...data.unread.map((u) => ({ ...u, upload_id: u.id, unread: true })), ...data.passport.documents];
  return [h("header", {}, h("h2", {}, `${papers.length} ${papers.length === 1 ? "paper" : "papers"}`), h("p", { class: "soft" }, "Remove a paper and every fact that came only from it disappears too.")),
    data.is_sample ? null : dropBox(true),
    h("ul", { class: "papers" }, papers.map((p) => {
      const look = h("button", { class: "look", "aria-label": `Open ${p.file_name}`, onclick: () => showPaper(p.upload_id) });
      fetch(`/api/papers/${p.upload_id}/pages/1`).then(async (a) => {
        if (!a.ok) return;
        if (a.headers.get("content-type").startsWith("image/")) look.append(h("img", { src: URL.createObjectURL(await a.blob()), alt: "" }));
        else look.append(h("div", { class: "text" }, (await a.text()).slice(0, 260)));
      }).catch(() => {});
      return h("li", { class: "paper" }, look, h("div", {}, h("b", {}, p.unread ? "Not read yet" : TYPES[p.document_type]), h("p", { class: "small soft", style: "overflow-wrap:anywhere" }, p.unread ? p.file_name : [day(p.document_date), p.doctor || p.facility].filter(Boolean).join(" · "))),
        h("div", {}, h("button", { class: "button plain small", onclick: (e) => attempt(e.currentTarget, async () => { update(await api(`papers/${p.upload_id}`, "DELETE")); toast("Paper removed."); }) }, "Remove")));
    }))];
}

// --- Putting it together --------------------------------------------------------------------------------

const VIEWS = { check: checkView, passport: passportView, trends: trendsView, explain: explainView, doctor: doctorView, form: formView, papers: papersView };

function progress() {
  if (job.state === "reading") return h("div", { class: "banner", role: "status" }, h("b", {}, `Reading page ${Math.min(job.done + 1, job.total)} of ${job.total}`), h("div", { class: "bar" }, h("i", { style: `width:${(100 * job.done) / job.total}%` })), h("span", { class: "small" }, "Usually 10 to 20 seconds a page"));
  if (data.unread.length) return h("div", { class: "banner" }, h("b", {}, `${data.unread.length} ${data.unread.length === 1 ? "paper has" : "papers have"} not been read yet`), h("button", { class: "button", onclick: (e) => attempt(e.currentTarget, readPapers) }, "Read now"));
  return null;
}

function draw() {
  const started = data.passport.documents.length || data.unread.length;
  document.querySelector(".site-foot").hidden = false;
  if (!started) {
    whoBox.replaceChildren();
    main.replaceChildren(...startPage());
    return;
  }
  whoBox.replaceChildren(h("div", {}, h("b", {}, data.passport.profile.full_name || "Your passport"), " ", h("span", { class: "small" }, data.is_sample ? "(made-up sample patient)" : "")),
    h("button", { class: "button plain", onclick: (e) => attempt(e.currentTarget, async () => {
      if (!data.is_sample && !confirm("Delete this passport and all its papers? This cannot be undone.")) return;
      await api("passport", "DELETE");
      history.replaceState(null, "", location.pathname);
      job = { state: "idle" };
      update(await api("passport"));
    }) }, data.is_sample ? "Close this folder" : "Delete everything"));
  const here = tab(), count = openIssues().length;
  main.replaceChildren(h("div", { class: "work" },
    h("nav", { class: "tabs", "aria-label": "Parts of the passport" }, TABS.map(([id, name]) => h("button", { class: "tab", "aria-current": id === here ? "page" : null, onclick: () => { location.hash = id; } }, name, id === "check" && count ? h("span", { class: "count", "aria-label": `${count} open` }, String(count)) : null))),
    h("div", { class: "sheet" }, [progress(), VIEWS[here]()].flat().filter(Boolean))));
}

addEventListener("hashchange", () => { if (data) { draw(); scrollTo(0, 0); } });
document.querySelector(".brand").addEventListener("click", (e) => { if (data && location.hash) { e.preventDefault(); location.hash = "check"; } });
api("passport").then(async (fresh) => {
  update(fresh);
  if ((await api("read")).state === "reading") { job = await api("read"); readPapers(); }
}).catch((error) => main.replaceChildren(h("p", { class: "empty", style: "margin:60px 0" }, error.message)));
