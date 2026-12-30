// The palette: ⌘K or Ctrl-K, or / outside a field, or the sidebar's Search opens the shell's <dialog>; what is typed is
// asked of /search as JSON, debounced, a newer ask aborting the older; each result a row cloned from its <template>,
// its words set as text and its link only where it is a path of the page's own; ↑ and ↓ choose, Enter follows the
// row chosen (with none, the form goes to /search), Escape closes and gives the focus back.
const WAIT = 150;
const dialog = document.getElementById("palette");
const field = document.getElementById("palette-q");
const list = document.getElementById("palette-list");
const none = document.getElementById("palette-none");
const line = document.getElementById("palette-line");
const rowMade = document.getElementById("palette-row");
const groupMade = document.getElementById("palette-group");
let opener = null;
let asking = null;
let waiting;
let rows = [];
let chosen = -1;

// A path of the page's own: one / first, never // or /\, and of this origin once resolved.
const own = (href) =>
  typeof href === "string" &&
  /^\/(?![/\\])/.test(href) &&
  new URL(href, window.location.origin).origin === window.location.origin;

const typing = (target) =>
  target instanceof HTMLElement && (target.isContentEditable || target.matches("input, textarea, select"));

const pick = (at) => {
  rows[chosen]?.setAttribute("aria-selected", "false");
  chosen = at;
  const row = rows[at];
  if (row) {
    row.setAttribute("aria-selected", "true");
    field.setAttribute("aria-activedescendant", row.id);
    row.scrollIntoView({ block: "nearest" });
  } else {
    field.removeAttribute("aria-activedescendant");
  }
  const said = row?.dataset.line || "";
  line.querySelector("code").textContent = said;
  line.hidden = said === "";
};

const drawn = (said, q) => {
  list.replaceChildren();
  rows = [];
  chosen = -1;
  for (const [at, group] of (Array.isArray(said?.groups) ? said.groups : []).entries()) {
    const made = groupMade.content.firstElementChild.cloneNode(true);
    const head = made.querySelector(".pal-head");
    head.textContent = String(group?.name ?? "");
    head.id = `palette-g${at}`;
    made.setAttribute("aria-labelledby", head.id);
    for (const one of Array.isArray(group?.results) ? group.results : []) {
      const row = rowMade.content.firstElementChild.cloneNode(true);
      row.id = `palette-r${rows.length}`;
      if (own(one?.href)) row.setAttribute("href", one.href);
      row.querySelector(".pal-title").textContent = String(one?.title ?? "");
      row.querySelector(".pal-sub").textContent = String(one?.sub ?? "");
      row.dataset.line = typeof one?.line === "string" ? one.line : "";
      made.append(row);
      rows.push(row);
    }
    if (made.querySelector("[role=option]")) list.append(made);
  }
  list.hidden = rows.length === 0;
  field.setAttribute("aria-expanded", String(rows.length > 0));
  none.textContent = q && rows.length === 0 ? "Nothing matches: press Enter to search every page." : "";
  pick(rows.findIndex((row) => row.hasAttribute("href")));
};

const ask = async (q) => {
  asking?.abort();
  asking = null;
  if (q === "") {
    drawn(null, q);
    return;
  }
  const mine = new AbortController();
  asking = mine;
  try {
    const answer = await fetch(`/search?${new URLSearchParams({ q })}`, {
      headers: { accept: "application/json" },
      credentials: "same-origin",
      signal: mine.signal,
    });
    const said = answer.ok ? await answer.json() : null;
    if (asking === mine) drawn(said, q);
  } catch (failure) {
    if (failure.name !== "AbortError" && asking === mine) drawn(null, q);
  }
};

const typed = () => {
  clearTimeout(waiting);
  pick(-1);
  const q = field.value.trim();
  waiting = setTimeout(() => ask(q), WAIT);
};

const open = (from) => {
  if (!dialog || dialog.open) return;
  opener = from instanceof HTMLElement ? from : document.activeElement;
  dialog.showModal();
  field.focus();
};

const closed = () => {
  clearTimeout(waiting);
  asking?.abort();
  asking = null;
  field.value = "";
  drawn(null, "");
  const back = opener;
  opener = null;
  if (back instanceof HTMLElement && back.isConnected) back.focus();
};

const moved = (by) => {
  const linked = rows.filter((row) => row.hasAttribute("href"));
  if (linked.length === 0) return;
  const at = linked.indexOf(rows[chosen]);
  pick(rows.indexOf(linked[(at + by + linked.length) % linked.length]));
};

const keyed = (event) => {
  if (event.defaultPrevented || event.isComposing) return;
  const command = (event.metaKey || event.ctrlKey) && !event.altKey && !event.shiftKey;
  if (command && event.key.toLowerCase() === "k") {
    event.preventDefault();
    if (dialog.open) dialog.close();
    else open(document.activeElement);
  } else if (event.key === "/" && !event.metaKey && !event.ctrlKey && !event.altKey && !typing(event.target)) {
    if (dialog.open) return;
    event.preventDefault();
    open(document.activeElement);
  }
};

const chose = (event) => {
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    moved(event.key === "ArrowDown" ? 1 : -1);
  } else if (event.key === "Enter" && rows[chosen]?.hasAttribute("href")) {
    event.preventDefault();
    window.location.assign(rows[chosen].getAttribute("href"));
  } else if (event.key === "Escape") {
    event.preventDefault();
    dialog.close();
  }
};

const clicked = (event) => {
  const link = event.target instanceof Element ? event.target.closest("a[data-palette]") : null;
  if (!link || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  open(link);
};

if (dialog && field && list && none && line && rowMade && groupMade) {
  document.addEventListener("keydown", keyed);
  document.addEventListener("click", clicked);
  field.addEventListener("input", typed);
  field.addEventListener("keydown", chose);
  dialog.addEventListener("close", closed);
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
  });
}
