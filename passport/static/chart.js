// One small line chart per test: the values over time, on top of the normal range.
import { capital, day, h, svg } from "./dom.js";

function limits(text) {
  const clean = (text || "").replace(/,/g, "");
  let m = clean.match(/^\D*?(\d+(?:\.\d+)?)\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)/i);
  if (m) return [+m[1], +m[2]];
  m = clean.match(/^\s*(?:<=?|≤|up\s?to)\s*(\d+(?:\.\d+)?)/i);
  if (m) return [null, +m[1]];
  m = clean.match(/^\s*(?:>=?|≥)\s*(\d+(?:\.\d+)?)/);
  return m ? [+m[1], null] : null;
}

export function drawTrend(trend) {
  const W = 300, H = 132, left = 8, right = 292, top = 16, bottom = 104;
  const range = limits(trend.reference_range);
  const values = trend.points.map((p) => p.value);
  const all = [...values, ...(range ?? []).filter((v) => v != null)];
  let low = Math.min(...all), high = Math.max(...all);
  // Without a normal range, a small change must not fill the whole chart.
  const span = Math.abs(high) * (range ? 0 : 0.3);
  if (high - low < span) { const middle = (high + low) / 2; low = middle - span / 2; high = middle + span / 2; }
  const pad = (high - low || 1) * 0.16;
  low -= pad; high += pad;
  const times = trend.points.map((p) => +new Date(p.date));
  const x = (t) => left + 10 + ((t - times[0]) / (times.at(-1) - times[0] || 1)) * (right - left - 20);
  const y = (v) => bottom - ((v - low) / (high - low)) * (bottom - top);
  const last = trend.points.at(-1);
  const places = Math.max(...values.map((v) => `${v}`.split(".")[1]?.length ?? 0));

  const tip = h("div", { class: "tip", hidden: true });
  const picture = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `${trend.test_name}, ${trend.direction}: ${trend.points.map((p) => `${p.value} on ${day(p.date)}`).join(", ")}` });
  if (range) {
    const upper = y(range[1] ?? high), lower = y(range[0] ?? low);
    picture.append(svg("rect", { class: "range", x: left, width: right - left, y: upper, height: Math.max(2, lower - upper), rx: 3 }));
  }
  picture.append(svg("polyline", { class: "line", points: trend.points.map((p, i) => `${x(times[i])},${y(p.value)}`).join(" ") }));
  trend.points.forEach((p, i) => {
    const out = p.flag === "high" || p.flag === "low";
    picture.append(svg("circle", { class: `dot${out ? " out" : ""}`, cx: x(times[i]), cy: y(p.value), r: 5 }));
    const hit = svg("circle", { class: "hit", cx: x(times[i]), cy: y(p.value), r: 16, tabindex: 0, role: "button", "aria-label": `${p.value} ${trend.unit ?? ""} on ${day(p.date)}${out ? `, ${p.flag}` : ""}` });
    const show = () => {
      tip.textContent = `${p.value} ${trend.unit ?? ""} · ${day(p.date)}${out ? ` · ${p.flag}` : ""}`;
      tip.hidden = false;
      const dot = hit.getBoundingClientRect(), card = tip.parentElement.getBoundingClientRect();
      const half = tip.offsetWidth / 2;
      tip.style.left = `${Math.min(card.width - half - 4, Math.max(half + 4, dot.left - card.left + dot.width / 2))}px`;
      tip.style.top = `${dot.top - card.top + 8}px`;
    };
    for (const name of ["pointerenter", "focus", "click"]) hit.addEventListener(name, show);
    for (const name of ["pointerleave", "blur"]) hit.addEventListener(name, () => (tip.hidden = true));
    picture.append(hit);
  });
  const month = (t) => new Date(t).toLocaleDateString("en-GB", { month: "short", year: "numeric" });
  picture.append(svg("text", { x: left, y: H - 8 }, month(times[0])), svg("text", { x: right, y: H - 8, "text-anchor": "end" }, month(times.at(-1))));

  const outside = last.flag === "high" || last.flag === "low";
  return h("section", { class: "chart" },
    h("h3", {}, trend.test_name),
    h("div", { class: "row", style: "margin:4px 0 6px" }, h("span", { class: "now" }, last.value.toFixed(places)), h("span", { class: "soft" }, trend.unit ?? ""),
      last.flag === "unknown" ? null : h("span", { class: `pill ${outside ? last.flag : "ok"}` }, outside ? capital(last.flag) : "In range")),
    picture, tip,
    h("p", { class: "small soft" }, `${capital(trend.direction)}${range ? `. Green shows the normal range, ${trend.reference_range}.` : ". The report gives no normal range."}`));
}
