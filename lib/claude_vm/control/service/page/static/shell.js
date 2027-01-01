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

// method's answer, asked with no argument; an answer the page refused raises, as one that never came does.
const called = async (method) => {
  const answer = await fetch(`/call/${method}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: "{}",
    credentials: "same-origin",
  });
  if (!answer.ok) throw new Error(`${method} was answered ${answer.status}`);
  return answer.json();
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

// The fleet's Refresh (S1): the read asked now, a due read asked once more after a short wait; a read that runs
// followed to its end, then the page drawn again from what it read; a recent one drawn again at once.
const REFRESH = "/refresh";
const JOB = /^[0-9a-f]{16}$/;
const AGAIN = 2000;
const asked = () => called("status.refresh");
const refreshing = (busy) => {
  for (const button of document.querySelectorAll(`form[action="${REFRESH}"] button`)) button.disabled = busy;
};
const followed = (job) => {
  told("Reading every host: this page is drawn again when the read ends.");
  const source = new EventSource(`/jobs/${job}/events?after=0`);
  const ended = () => {
    source.close();
    location.reload();
  };
  source.addEventListener("end", ended);
  source.addEventListener("error", ended);
};
const refreshed = async (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement) || form.getAttribute("action") !== REFRESH) return;
  event.preventDefault();
  refreshing(true);
  try {
    let answer = await asked();
    if (answer.result?.state === "due") {
      told("The read is asked for: waiting for it to start.");
      await new Promise((done) => setTimeout(done, AGAIN));
      answer = await asked();
    }
    const { state, job_id: job } = answer.result ?? {};
    if (state === "running" && JOB.test(job ?? "")) return followed(job);
    if (state === "recent") {
      told("The newest read ended under a minute ago: drawing it.");
      return location.reload();
    }
    refreshing(false);
    told(answer.error ? `Not read: ${answer.error.message}` : "The read is asked for: Refresh again to follow it.");
  } catch {
    refreshing(false);
    told("The controller did not answer. Try again.");
  }
};

// A VM's menu or the hosts' scope opened by its button: the focus put on its first item, as More's sheet does;
// Escape closes it, and the browser gives the focus back to the button.
const popped = (event) => {
  const pop = event.target;
  if (event.newState !== "open" || !(pop instanceof HTMLElement) || !pop.classList.contains("pop")) return;
  const shown = [...pop.querySelectorAll("a, button")].filter((one) => one.getClientRects().length > 0);
  (shown.find((one) => one.getAttribute("aria-current") === "true") || shown[0])?.focus();
};

// The Inbox's badge (S6): inbox.read asked every data-poll seconds while the page is shown, and once each time it is
// shown again; each badge's number, what needs the person (counts.total but the setup tasks), written as text, "N+"
// where capped, "99+" past 99, hidden at 0. An answer refused or failed leaves the badge as it was. With no data-poll
// (a review owed, or no read admitted) nothing is asked.
const EVERY = Number(document.body.dataset.poll || 0) * 1000;
let ticking;
const tallied = async () => {
  try {
    const { result } = await called("inbox.read");
    const total = result?.counts?.total;
    const setup = result?.counts?.setup ?? 0;
    if (![total, setup].every((n) => Number.isInteger(n) && n >= 0)) return;
    const needs = Math.max(0, total - setup);
    const said = needs > 99 ? "99+" : result.capped === true ? `${needs}+` : String(needs);
    for (const badge of document.querySelectorAll("[data-inbox]")) {
      badge.textContent = said;
      badge.hidden = needs === 0;
    }
  } catch {
    // A failed read leaves the badge as it was.
  }
};
// Runs' count: job.list asked with the Inbox's read above and once as a run this page follows ends (runs.js), the
// jobs it lists counted that a device asked for, a person's or an agent's and none the schedule starts, as the server
// counts them; hidden at 0. An answer refused or failed leaves the count as it was.
const counted = async () => {
  const counts = [...document.querySelectorAll("[data-running]")];
  if (counts.length === 0) return;
  try {
    const { result } = await called("job.list");
    if (!Array.isArray(result?.jobs)) return;
    const running = result.jobs.filter((job) => job.device).length;
    for (const count of counts) {
      count.querySelector("[data-n]").textContent = String(running);
      count.hidden = running === 0;
    }
  } catch {
    // A failed read leaves the count as it was.
  }
};
const again = () => {
  tallied();
  counted();
};
const ticked = () => {
  clearInterval(ticking);
  ticking = document.visibilityState === "visible" ? setInterval(again, EVERY) : undefined;
};
if (EVERY > 0) {
  ticked();
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") again();
    ticked();
  });
}

document.addEventListener("runended", counted);
document.addEventListener("submit", refreshed);
document.addEventListener("toggle", popped, true);
document.addEventListener("submit", switched);
document.addEventListener("input", filtered);
document.addEventListener("copied", () => told("Copied."));
document.addEventListener("uncopied", () => told("Not copied: select the line and copy it."));
sheet?.addEventListener("toggle", opened);
