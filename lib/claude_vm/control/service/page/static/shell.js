import { heard, STALE } from "./stream.js";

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

// The fleet's Refresh (S1): the read asked for now, asked again every AGAIN while it is due until it runs, MOST times at
// most and never while the page is hidden; then followed to its end, whereupon the page is drawn again from what it
// read. A stream cut, or silent for STALE, before the read's end is no end: what runs is asked again. A recent read is
// drawn at once. What is waited for, and why it ended with nothing drawn, is said in the page's header (data-reading),
// over no button; the read followed (data-job) is the person's, so Runs' count holds it though the schedule starts it.
const REFRESH = "/refresh";
const JOB = /^[0-9a-f]{16}$/;
const AGAIN = 2000;
const MOST = 60;
const refreshing = (busy) => {
  for (const button of document.querySelectorAll(`form[action="${REFRESH}"] button`)) button.disabled = busy;
};
const later = async () => {
  await new Promise((done) => setTimeout(done, AGAIN));
  if (document.visibilityState === "hidden") {
    await new Promise((done) => document.addEventListener("visibilitychange", done, { once: true }));
  }
};
const reading = document.querySelector("[data-reading]");
const waits = (said) => {
  if (reading) reading.textContent = said;
};
const followed = (job) =>
  new Promise((done) => {
    const source = new EventSource(`/jobs/${job}/events?after=0`);
    const quiet = heard(source);
    const closed = (ended) => {
      clearInterval(looking);
      source.close();
      done(ended);
    };
    const looking = setInterval(() => {
      if (document.visibilityState === "visible" && quiet() > STALE) closed(false);
    }, AGAIN);
    source.addEventListener("end", () => closed(true));
    source.addEventListener("error", () => closed(false));
  });
// What a press ends with: "" where the page is to be drawn again, or why it is not.
const read = async () => {
  let following = "";
  for (let asked = 0; asked < MOST; asked += 1) {
    const { error, result } = await called("status.refresh");
    if (error) return `Not read: ${error.message}`;
    const { state, job_id: job } = result ?? {};
    const running = state === "running" && JOB.test(job ?? "");
    if (following !== "" && job !== following) return "";
    if (running) {
      following = job;
      if (reading && reading.dataset.job !== job) {
        reading.dataset.job = job;
        counted();
      }
      waits("Reading every host: this page is drawn again when the read ends.");
      if (await followed(job)) return "";
    } else if (state === "recent") {
      waits("The newest read ended under a minute ago: drawing it.");
      return "";
    } else {
      waits("The read is asked for: waiting for it to start.");
    }
    await later();
  }
  return following === ""
    ? "The read was asked for and has not started yet: Runs lists it once it does."
    : "The read is still running: Runs shows it.";
};
const refreshed = async (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement) || form.getAttribute("action") !== REFRESH) return;
  event.preventDefault();
  refreshing(true);
  const why = await read().catch(() => "The controller did not answer. Try again.");
  if (why === "") {
    location.reload();
    return;
  }
  refreshing(false);
  waits(why);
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
// where capped, "99+" past 99, hidden at 0; and, by the same number, the fleet's heading over what needs the person,
// its card hidden at 0, and the line under the Inbox's. An answer refused or failed leaves each as it was. With no
// data-poll (a review owed, or no read admitted) nothing is asked.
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
    const count = result.capped === true ? `${needs}+` : String(needs);
    for (const line of document.querySelectorAll("[data-needs]")) {
      line.textContent = `${count} ${count === "1" ? "thing needs" : "things need"} you`;
      line.closest(".needs")?.toggleAttribute("hidden", needs === 0);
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
    const running = result.jobs.filter((job) => job.device || job.id === reading?.dataset.job).length;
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
