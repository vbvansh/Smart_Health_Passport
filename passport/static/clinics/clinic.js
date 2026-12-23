// Moves between the pages of a demo clinic form. Nothing is ever sent anywhere.
const form = document.querySelector("form");
const pages = [...document.querySelectorAll("[data-page]")];
const show = (number) => {
  pages.forEach((page, i) => (page.hidden = i !== number));
  const steps = document.querySelector(".steps");
  if (steps) steps.textContent = `Page ${number + 1} of ${pages.length}`;
};
pages.forEach((page, i) => {
  page.querySelector(".next")?.addEventListener("click", () => show(i + 1));
  page.querySelector(".back")?.addEventListener("click", () => show(i - 1));
});
if (pages.length) show(0);
form.addEventListener("submit", (event) => {
  event.preventDefault();
  form.dataset.submitted = "true";
  const done = document.createElement("p");
  done.className = "sent";
  done.textContent = "This clinic is made up, so nothing was sent.";
  form.replaceWith(done);
});
