import { enhance } from "/api/family/uri-links.js";
import "/api/family/related.js";

const requested = new URLSearchParams(location.search).get("lang");
export const lang = /^en(?:-|$)/i.test(requested || "") ? "en" : "es";
export const tr = (es, en) => lang === "en" ? en : es;

export function localize() {
  document.documentElement.lang = lang;
  if (lang === "en") {
    for (const element of document.querySelectorAll("[data-en]")) {
      element.textContent = element.dataset.en;
    }
    for (const element of document.querySelectorAll("[data-en-label]")) {
      element.setAttribute("aria-label", element.dataset.enLabel);
    }
    for (const link of document.querySelectorAll("[data-app-page]")) {
      const url = new URL(link.href);
      url.searchParams.set("lang", lang);
      link.href = url.href;
    }
  }
  const link = document.getElementById("language");
  function languageHref() {
    const url = new URL(location.href);
    url.searchParams.set("lang", tr("en", "es"));
    link.href = url.href;
  }
  link.textContent = tr("English", "Español");
  link.lang = tr("en", "es");
  languageHref();
  window.addEventListener("hashchange", languageHref);
  link.addEventListener("pointerdown", languageHref);
  link.addEventListener("focus", languageHref);
}

const arrivalTimers = new WeakMap();

export function moveTo(target) {
  const smooth = !matchMedia("(prefers-reduced-motion: reduce)").matches;
  target.scrollIntoView({ block: "center", behavior: smooth ? "smooth" : "instant" });
  target.focus({ preventScroll: true });
}

export function arrive(target, title) {
  document.getElementById("arrival-status").textContent =
    tr(`Abierto desde la familia: ${title}`, `Opened from the family: ${title}`);
  target.setAttribute("data-hoard-arrived", "");
  moveTo(target);
  clearTimeout(arrivalTimers.get(target));
  arrivalTimers.set(target, setTimeout(() => target.removeAttribute("data-hoard-arrived"), 4000));
}

export function linkReadOnly(root) {
  return enhance(root, { lang, describe: false });
}

export function relatedPanel() {
  const element = document.getElementById("related");
  const section = document.getElementById("related-section");
  const shortcut = document.getElementById("related-shortcut");
  const waiting = document.getElementById("related-waiting");
  const shadow = element.shadowRoot;
  const opener = enhance(shadow, { lang, describe: false });
  let timer;

  // Use the same resolver and open action as inline family links.
  function openRelated(event) {
    const anchor = event.composedPath().find(part => part.dataset?.uri);
    if (!anchor || (event.type === "auxclick" && event.button !== 1)) return;
    if (event.type === "click" && event.button !== 0) return;
    event.preventDefault();
    event.stopPropagation();
    opener.open(anchor, { tab: event.ctrlKey || event.metaKey || event.button === 1 });
  }
  shadow.addEventListener("click", openRelated, true);
  shadow.addEventListener("auxclick", openRelated, true);
  element.lang = lang;
  shortcut.onclick = () => moveTo(section);
  element.addEventListener("hoard-related-state", event => {
    clearTimeout(timer);
    waiting.textContent = "";
    const links = [...shadow.querySelectorAll("a[data-uri]")];
    for (const link of links) {
      link.dataset.hoardUri = link.dataset.uri;
    }
    shortcut.textContent = tr("Relacionado", "Related") + (links.length ? ` (${links.length})` : "");
    if (event.detail.state === "loading") {
      timer = setTimeout(() => { waiting.textContent = tr("Sigue buscando…", "Still looking…"); }, 1200);
    }
  });
  return (uri, title) => {
    const visible = Boolean(uri);
    section.hidden = shortcut.hidden = !visible;
    if (visible) {
      element.setAttribute("item-title", title || "");
      element.setAttribute("uri", uri);
    } else {
      clearTimeout(timer);
      waiting.textContent = "";
      element.removeAttribute("item-title");
      element.removeAttribute("uri");
    }
  };
}
