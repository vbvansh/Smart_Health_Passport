// Small helpers shared by every page. Text is always added as text, never as HTML,
// so nothing written on an uploaded paper can run as code.

export function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props ?? {})) {
    if (value == null || value === false) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (name === "class") node.className = value;
    else if (name in node && typeof value !== "string") node[name] = value;
    else node.setAttribute(name, value === true ? "" : value);
  }
  node.append(...children.flat(Infinity).filter((c) => c != null && c !== false));
  return node;
}

export function svg(tag, props = {}, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(props)) node.setAttribute(name, value);
  node.append(...children.flat());
  return node;
}

export async function api(path, method = "GET", body) {
  const options = { method, headers: {} };
  if (body instanceof FormData) options.body = body;
  else if (body !== undefined) {
    options.body = JSON.stringify(body);
    options.headers["Content-Type"] = "application/json";
  }
  let answer;
  try {
    answer = await fetch(`/api/${path}`, options);
  } catch {
    throw new Error("The website cannot be reached. Check your internet connection and try again.");
  }
  if (answer.ok) return answer.json();
  const problem = await answer.json().catch(() => ({}));
  throw new Error(typeof problem.detail === "string" ? problem.detail : "That did not work. Please try again.");
}

export function toast(message, bad = false) {
  document.querySelector(".toast")?.remove();
  const box = h("div", { class: `toast${bad ? " bad" : ""}`, role: bad ? "alert" : "status" }, message);
  document.body.append(box);
  setTimeout(() => box.remove(), bad ? 8000 : 3500);
}

export const day = (text) =>
  text ? new Date(`${text}T00:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : "No date";

// Keeps "1-0-1" on one line, because a dose split over two lines is easy to misread.
export const unbroken = (text) => (text ?? "").replace(/(?<=[\d½])-(?=[\d½])/g, "\u2011");

export const capital = (text) => (text ? text[0].toUpperCase() + text.slice(1) : "");
