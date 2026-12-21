// The frame of the app: which view and which panel show, menus that hang from a key, and the light under the pointer.
const shell = document.getElementById("shell");
const steps = [...document.querySelectorAll("[data-show]")];
const available = () => new Set([...document.querySelectorAll("#stage > [data-pane]:not([hidden])")].map(pane => pane.dataset.pane));

export function show(view) {
  const there = available();
  if (!there.has(view)) view = ["result", "lot", "edit", "board"].find(name => there.has(name)) || "none";
  shell.dataset.view = view;
  const group = document.getElementById("views");
  if (group) group.hidden = steps.filter(step => there.has(step.dataset.show)).length < 2;
  for (const step of steps) {
    step.hidden = !there.has(step.dataset.show);
    step.setAttribute("aria-pressed", String(step.dataset.show === view));
  }
}
export const reviewViews = () => show(shell.dataset.view);

export function panel(name) {
  if (name) shell.dataset.ve = name;
  else delete shell.dataset.ve;
  for (const key of document.querySelectorAll("[data-panel]")) key.setAttribute("aria-expanded", String(key.dataset.panel === name));
}

// Whoever moves the focus inside a hidden view opens it first.
export function reveal(target) {
  const pane = target.closest("#stage > [data-pane]");
  if (pane && !pane.hidden && shell.dataset.view !== pane.dataset.pane) show(pane.dataset.pane);
  const side = target.closest(".h-lateral, .h-inspector");
  if (matchMedia("(max-width: 760px)").matches) panel(side ? (side.matches(".h-lateral") ? "lateral" : "inspector") : null);
  for (let node = target.parentElement; node; node = node.parentElement) if (node.localName === "details") node.open = true;
}

if (shell) {
  for (const step of steps) step.onclick = () => show(step.dataset.show);
  for (const key of document.querySelectorAll("[data-panel]")) key.onclick = () => panel(shell.dataset.ve === key.dataset.panel ? null : key.dataset.panel);
  const hanging = () => document.querySelectorAll("details.hang[open]");
  addEventListener("pointerdown", event => { for (const menu of hanging()) if (!menu.contains(event.target)) menu.open = false; });
  addEventListener("keydown", event => {
    if (event.key !== "Escape") return;
    const menu = [...hanging()].at(-1);
    if (menu) { menu.open = false; menu.querySelector("summary").focus(); } else if (shell.dataset.ve) panel(null);
  });
  addEventListener("pointermove", event => {
    const key = event.target.closest?.(".h-btn");
    if (key) key.style.setProperty("--x", event.clientX - key.getBoundingClientRect().x + "px");
  }, { passive: true });
}
