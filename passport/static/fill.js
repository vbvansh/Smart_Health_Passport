// Reads the boxes of a form and types answers into them, like a careful person would.
// The same file is used by our website and by the browser robot in passport/autofill.py.
// It never presses a submit button.

(function (root) {
  // The words of a label, without the choices of a list that sits inside it.
  function words(node) {
    if (!node) return "";
    const copy = node.cloneNode(true);
    if (copy.nodeName !== "OPTION") copy.querySelectorAll?.("select, textarea, option").forEach((inner) => inner.remove());
    return copy.textContent.replace(/\s+/g, " ").trim();
  }
  const visible = (node) => !!(node.offsetWidth || node.offsetHeight || node.getClientRects().length);

  function labelOf(doc, box) {
    if (box.id) {
      const tied = doc.querySelector(`label[for="${CSS.escape(box.id)}"]`);
      if (tied) return words(tied);
    }
    const around = box.closest("label");
    if (around) return words(around);
    const named = box.getAttribute("aria-labelledby");
    if (named) return named.split(/\s+/).map((id) => words(doc.getElementById(id))).join(" ").trim();
    return box.getAttribute("aria-label") || box.placeholder || words(box.previousElementSibling) || box.name || "";
  }

  function sectionOf(box) {
    const group = box.closest("fieldset, section");
    return words(group?.querySelector("legend, h1, h2, h3"));
  }

  function readFields(doc) {
    const fields = [], groups = new Set();
    // Forget the previous page's marks, or page 2 would write into the hidden boxes of page 1.
    doc.querySelectorAll("[data-fill-key]").forEach((box) => delete box.dataset.fillKey);
    let number = 0;
    for (const box of doc.querySelectorAll("input, select, textarea")) {
      const type = (box.getAttribute("type") || box.tagName).toLowerCase();
      if (["hidden", "submit", "button", "reset", "file", "image", "search"].includes(type) || box.disabled || box.readOnly || !visible(box)) continue;
      if (type === "radio") {
        if (groups.has(box.name)) continue;
        groups.add(box.name);
        const all = [...doc.querySelectorAll(`input[type=radio][name="${CSS.escape(box.name)}"]`)];
        const key = `box-${++number}`;
        all.forEach((one) => (one.dataset.fillKey = key));
        fields.push({ key, kind: "radio", label: sectionOf(box) || box.name, options: all.map((one) => labelOf(doc, one) || one.value), section: "" });
        continue;
      }
      const key = `box-${++number}`;
      box.dataset.fillKey = key;
      const kind = { "select-one": "select", select: "select", textarea: "textarea", checkbox: "checkbox", date: "date", tel: "tel", email: "email", number: "number", password: "password" }[type] ?? "text";
      const options = kind === "select" ? [...box.options].map((o) => words(o)).filter(Boolean) : [];
      fields.push({ key, kind, label: labelOf(doc, box).slice(0, 300), options: options.slice(0, 300), section: sectionOf(box).slice(0, 300) });
    }
    return fields;
  }

  function typeInto(doc, answer) {
    const boxes = [...doc.querySelectorAll(`[data-fill-key="${answer.key}"]`)];
    if (!boxes.length || answer.value == null) return null;
    let box = boxes[0];
    if (box.type === "radio") {
      box = boxes.find((one) => (labelOf(doc, one) || one.value) === answer.value);
      if (!box) return null;
      box.checked = true;
    } else if (box.type === "checkbox") box.checked = answer.value === true;
    else if (box.tagName === "SELECT") {
      const option = [...box.options].find((o) => words(o) === answer.value);
      if (!option) return null;
      box.value = option.value;
    } else box.value = box.tagName === "TEXTAREA" ? answer.value : String(answer.value).replace(/\n/g, "; ");
    // Tell the page something changed, the way real typing does.
    for (const name of ["input", "change"]) box.dispatchEvent(new Event(name, { bubbles: true }));
    return box;
  }

  function nextButton(doc) {
    return [...doc.querySelectorAll("button, input[type=button], a[role=button]")].find(
      (b) => visible(b) && !b.disabled && b.type !== "submit" && /^(next|continue)\b/i.test(words(b) || b.value || ""));
  }

  root.FormTools = { readFields, typeInto, nextButton };
})(globalThis);
