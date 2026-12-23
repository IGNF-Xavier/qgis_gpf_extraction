// Page de documentation : repère dans le sommaire la rubrique en cours de lecture.
const links = [...document.querySelectorAll('#menu-doc a[href^="#"]')];
const targets = links.map((link) => document.getElementById(link.hash.slice(1)));
let waiting = false;

function mark() {
  waiting = false;
  // La rubrique en cours est la dernière dont le début a dépassé le quart haut de la fenêtre.
  const limit = window.innerHeight / 4;
  const atBottom = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2;
  let current = 0;
  targets.forEach((target, index) => {
    if (target && target.getBoundingClientRect().top <= limit) current = index;
  });
  if (atBottom) current = links.length - 1;
  links.forEach((link, index) => {
    if (index === current) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  });
}

addEventListener("scroll", () => {
  if (waiting) return;
  waiting = true;
  requestAnimationFrame(mark);
}, { passive: true });
addEventListener("resize", mark);
mark();

// Sur petit écran, le sommaire est replié : on le referme après un choix.
const button = document.querySelector(".fr-sidemenu__btn");
links.forEach((link, index) => {
  link.addEventListener("click", () => {
    if (button.getAttribute("aria-expanded") !== "true") return;
    button.click();
    // La fermeture du sommaire annule le défilement vers la rubrique : on le refait après.
    setTimeout(() => targets[index]?.scrollIntoView(), 400);
  });
});
