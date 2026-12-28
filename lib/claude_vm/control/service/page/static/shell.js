const VIEW = "/view";
const COLOURS = { light: "#fafaf9", dark: "#111113" };
const SCHEMES = ["light", "dark"];
const toast = document.getElementById("toast");
const sheet = document.getElementById("more");
let hiding;
let posting = Promise.resolve();
const pressed = { cmd: 0, theme: 0 };

const told = (said) => {
  if (!toast) return;
  toast.textContent = said;
  clearTimeout(hiding);
  hiding = setTimeout(() => {
    toast.textContent = "";
  }, 2500);
};

const colours = (theme) => {
  for (const meta of document.querySelectorAll('meta[name="theme-color"]')) meta.remove();
  for (const scheme of theme === "auto" ? SCHEMES : [theme]) {
    const meta = document.createElement("meta");
    meta.setAttribute("name", "theme-color");
    meta.setAttribute("content", COLOURS[scheme]);
    if (theme === "auto") meta.setAttribute("media", `(prefers-color-scheme: ${scheme})`);
    document.head.append(meta);
  }
};

const drawn = ({ cmd, theme }) => {
  document.body.dataset.cmd = cmd;
  if (theme === "auto") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
  colours(theme);
  for (const button of document.querySelectorAll(`form[action="${VIEW}"] button[name="cmd"]`)) {
    button.value = cmd === "on" ? "off" : "on";
    button.setAttribute("aria-checked", String(cmd === "on"));
  }
  for (const button of document.querySelectorAll(`form[action="${VIEW}"] button[name="theme"]`)) {
    button.setAttribute("aria-pressed", String(button.value === theme));
  }
};

const now = () => ({
  cmd: document.body.dataset.cmd === "on" ? "on" : "off",
  theme: document.documentElement.dataset.theme || "auto",
});

const held = now();

const kept = (body) =>
  fetch(VIEW, {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body,
    credentials: "same-origin",
    redirect: "manual",
  }).then(
    (answer) => answer.type === "opaqueredirect",
    () => false,
  );

const switched = (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement) || form.getAttribute("action") !== VIEW) return;
  event.preventDefault();
  const data = new FormData(form, event.submitter);
  const field = data.has("cmd") ? "cmd" : "theme";
  const value = String(data.get(field));
  const turn = ++pressed[field];
  drawn({ ...now(), [field]: value });
  const body = new URLSearchParams(data).toString();
  posting = posting.then(() => kept(body)).then((done) => {
    if (done) {
      held[field] = value;
      return;
    }
    if (turn === pressed[field]) drawn({ ...now(), [field]: held[field] });
    if (sheet?.matches(":popover-open")) sheet.hidePopover();
    told("Not kept: the controller refused it or did not answer. Try again.");
  });
};

const opened = (event) => {
  if (event.newState !== "open") return;
  const shown = [...sheet.querySelectorAll("a, button")].filter((one) => one.getClientRects().length > 0);
  (shown.find((one) => one.getAttribute("aria-current") === "page") || shown[0])?.focus();
};

const folds = new WeakMap();
const filtered = (event) => {
  const field = event.target;
  if (!(field instanceof HTMLInputElement) || !field.dataset.filter) return;
  const scope = document.getElementById(field.dataset.filter);
  if (!scope) return;
  const typed = field.value.trim().toLowerCase();
  const groups = [...scope.querySelectorAll("[data-group]")];
  if (typed !== "" && !folds.has(field)) folds.set(field, new Map(groups.map((group) => [group, group.open])));
  const was = typed === "" ? folds.get(field) : undefined;
  if (typed === "") folds.delete(field);
  for (const row of scope.querySelectorAll("[data-filtered]")) {
    row.hidden = typed !== "" && !(row.dataset.words || "").includes(typed);
  }
  for (const group of groups) {
    group.hidden = !group.querySelector("[data-filtered]:not([hidden])");
    if (typed !== "") group.open = !group.hidden;
    else if (was?.has(group)) group.open = was.get(group);
  }
  for (const count of document.querySelectorAll("[data-count]")) count.hidden = typed !== "";
  for (const link of document.querySelectorAll("a[data-jump]")) {
    link.hidden = Boolean(document.getElementById(link.hash.slice(1))?.hidden);
  }
  const none = scope.querySelector("[data-none]");
  if (none) none.hidden = Boolean(scope.querySelector("[data-filtered]:not([hidden])"));
};

document.addEventListener("submit", switched);
document.addEventListener("input", filtered);
document.addEventListener("copied", () => told("Copied."));
document.addEventListener("uncopied", () => told("Not copied: select the line and copy it."));
sheet?.addEventListener("toggle", opened);
