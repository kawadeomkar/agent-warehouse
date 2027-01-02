import { heard, STALE } from "./stream.js";

const LOOK = 5000;
const AGAIN = 3000;
const SOON = 2000;
const WAITING = 5000;
const LOG_MOST = 200;
const JOB = /^[0-9a-f]{16}$/;
const PAGE = /^https:\/\/(claude[.]com\/cai|claude[.]ai)\/oauth\/authorize[?][!-~]+$/;
const DEVICE = "https://github.com/login/device";
const DEVICE_CODE = /^[A-Z0-9]{4}-[A-Z0-9]{4}$/;
const CODE = /^[!-"$-~]{1,2047}#[!-"$-~]{1,2047}$/;
const OPEN = ["admitted", "running"];
const STATES = {
  admitted: ["Running", "busy"],
  running: ["Running", "busy"],
  cancelling: ["Stopping", "warn"],
  succeeded: ["Done", "ok"],
  failed: ["Failed", "bad"],
  cancelled: ["Cancelled", ""],
  declined: ["Declined", ""],
  lost: ["Lost", "bad"],
};
const NOT_A_CODE =
  "That is not a code as claude.ai shows one: copy the whole code from the claude.ai page and paste it again. Nothing was sent.";

const byId = (id) => document.getElementById(id);
const made = (tag, text, name) => {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (name) element.className = name;
  return element;
};
const said = (answer, otherwise) => answer?.error?.message || otherwise;
const request = () => crypto.randomUUID();

const call = async (method, params) => {
  try {
    const answer = await fetch(`/call/${method}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(params),
      credentials: "same-origin",
    });
    if (!answer.ok) return { error: { message: "The page refused this request." } };
    return await answer.json();
  } catch {
    return { error: { message: "The control VM did not answer: is Tailscale on?" } };
  }
};

const copy = (text) => {
  const line = made("div", undefined, "cline");
  line.append(made("code", text));
  const button = made("button", "Copy", "copy");
  button.type = "button";
  button.addEventListener("click", () => navigator.clipboard.writeText(text));
  line.append(button);
  return line;
};

// A repository's name as deploy's --repos takes one (schema/patterns.py's repos, each name): no leading dot or hyphen,
// at most 100 characters; and at most as many as the list's job keeps (github_repos.MOST).
const REPO = /^[A-Za-z0-9_][A-Za-z0-9._-]{0,99}$/;
const REPOS_MOST = 1000;
const AGAIN_MOST = 5;
const ago = (seconds) => {
  if (!(seconds >= 60)) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  return `${Math.floor(seconds / 3600)} h ago`;
};

// New VM's repositories: the list names.LIST_GITHUB makes (the form's data-list names the kind, its method and its
// event), answered at once where one is fresh, else its job followed to its event, or a list's job already running
// followed in its place; each name held to REPO and drawn as a checkbox by property and textContent, ticked at first as
// the default a deploy with no --repos clones (data-projects: github_projects' names, or every one where it names
// none), and each name typed before that the list lacks drawn as a ticked box of its own, marked typed. The ticks
// fill the repos field, left empty while they are the default, as --repos cannot ask to clone none; the words under
// the list say which. Where no list comes, the typed field stays.
const repositories = (form, redrawn) => {
  const box = byId("repolist");
  const field = form.elements.repos;
  const typed = byId("repos-typed");
  const told = byId("repos-said");
  const which = byId("repos-default");
  const unnamed = byId("repos-unnamed");
  const kind = form.dataset.list;
  if (!box || !field || !typed || !told || !which || !kind) return () => {};
  const projects = (form.dataset.projects || "").split(",").filter((name) => REPO.test(name));
  const fallback = form.dataset.default || "";
  let defaults = new Set();
  const ticked = () => [...box.querySelectorAll("input[type=checkbox]:checked")].map((input) => input.value);
  const synced = () => {
    if (typed.hidden) {
      const now = ticked();
      const same = now.length === defaults.size && now.every((name) => defaults.has(name));
      field.value = now.length === 0 || same ? "" : now.join(",");
      if (now.length === 0) {
        which.textContent = `None ticked: aw deploy cannot ask to clone none, so the default is cloned, ${fallback}.`;
      } else if (same) {
        which.textContent = `As ticked, the default: ${fallback}. No --repos is sent.`;
      } else {
        which.textContent = `Only the ${now.length} ticked ${now.length === 1 ? "is" : "are"} cloned (--repos).`;
      }
    } else if (field.value.trim()) {
      which.textContent = "Only the names given are cloned.";
    } else {
      which.textContent = `None given: a deploy with no --repos clones the default, ${fallback}.`;
    }
  };
  const boxed = (name, checked, kept) => {
    const label = made("label", undefined, kept ? "ck" : "ck typed");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.value = name;
    input.checked = checked;
    label.append(input, made("span", kept ? name : `${name} (typed, not in the list)`));
    return label;
  };
  const drawn = (names, at) => {
    const kept = [...new Set(names.filter((name) => typeof name === "string" && REPO.test(name)))].slice(0, REPOS_MOST);
    if (kept.length === 0) {
      told.textContent = "GitHub lists no repository of the fleet's account that a VM can clone.";
      return;
    }
    defaults = new Set(projects.length ? kept.filter((name) => projects.includes(name)) : kept);
    const given = field.value.split(",").map((name) => name.trim()).filter(Boolean);
    const others = given.filter((name) => !kept.includes(name));
    const ticks = given.length ? new Set(given) : defaults;
    const items = [...kept.map((name) => boxed(name, ticks.has(name), true)), ...others.map((name) => boxed(name, true, false))];
    box.replaceChildren(...items);
    box.hidden = false;
    typed.hidden = true;
    const seconds = Date.now() / 1000 - at;
    told.textContent = `Listed ${ago(seconds)}.`;
    synced();
    redrawn();
  };
  const failed = (why) => {
    if (why && why === form.dataset.unnamed) {
      unnamed.hidden = false;
      told.textContent = "";
      return;
    }
    told.textContent = `The list was not made${why ? `: ${oneLine(why)}` : "."} Type the names instead.`;
  };
  const follow = (job) => {
    let seq = 0;
    let names = null;
    let why = "";
    let tries = 0;
    told.textContent = "Listing the repositories…";
    const open = () => {
      const source = new EventSource(`/jobs/${job}/events?after=${seq}`);
      source.addEventListener("event", (message) => {
        const number = Number(message.lastEventId);
        if (Number.isInteger(number) && number > seq) seq = number;
        try {
          const event = JSON.parse(message.data);
          if (event.kind === kind && Array.isArray(event.data?.names)) names = event.data.names;
          else if (event.kind === "end" && typeof event.text === "string") why = event.text;
        } catch {
          return;
        }
      });
      source.addEventListener("end", (message) => {
        source.close();
        let state = "";
        try {
          state = JSON.parse(message.data).state;
        } catch {
          state = "";
        }
        if (state === "succeeded" && names) drawn(names, Date.now() / 1000);
        else failed(why);
      });
      source.addEventListener("error", () => {
        source.close();
        tries += 1;
        if (tries < AGAIN_MOST) setTimeout(open, AGAIN);
        else failed("");
      });
    };
    open();
  };
  const asked = async () => {
    if (JOB.test(form.dataset.following || "")) {
      follow(form.dataset.following);
      return;
    }
    const answer = await call(kind, { request_id: request() });
    const result = answer.result;
    if (result?.state === "recent" && Array.isArray(result.names) && typeof result.listed_at === "number") {
      drawn(result.names, result.listed_at);
    } else if (typeof result?.id === "string" && JOB.test(result.id)) {
      follow(result.id);
    } else {
      failed(said(answer, ""));
    }
  };
  asked();
  return synced;
};

const newForm = (form) => {
  const line = byId("line");
  const copyline = byId("copyline");
  const create = byId("create");
  const named = byId("namesaid");
  const summary = byId("summary");
  const login = byId("login");
  const sizeheld = byId("sizeheld");
  let held = Boolean(sizeheld && !sizeheld.hidden);
  const hints = new Map([...form.querySelectorAll("small[data-for]")].map((small) => [small.dataset.for, small.textContent]));
  let asked = 0;
  let timer;
  let sent = false;
  const shown = (answer) => {
    line.textContent = answer.line;
    const signs = typeof answer.login === "string" ? answer.login : "";
    if (login) {
      login.textContent = signs;
      login.hidden = !signs;
    }
    copyline.dataset.copy = signs ? `${answer.line}
${signs}` : answer.line;
    held = answer.held === true;
    if (sizeheld) sizeheld.hidden = !held;
    const which = byId("repos-default");
    if (which && answer.refused.repos) which.textContent = answer.refused.repos;
    which?.classList.toggle("err", Boolean(answer.refused.repos));
    for (const small of form.querySelectorAll("small[data-for]")) {
      const refused = answer.refused[small.dataset.for];
      small.textContent = refused || hints.get(small.dataset.for);
      small.classList.toggle("err", Boolean(refused));
      const element = form.elements[small.dataset.for];
      if (element instanceof HTMLInputElement) element.classList.toggle("bad", Boolean(refused));
    }
    const whole = byId("said");
    whole.textContent = answer.said.join(" ");
    whole.hidden = answer.said.length === 0;
    if (named) named.textContent = typeof answer.name === "string" ? answer.name : "";
    const room = answer.room;
    if (room && typeof room.host === "string") {
      for (const place of form.querySelectorAll("[data-room]")) {
        if (place.dataset.room === room.host && typeof room.room === "string") place.textContent = room.room;
      }
      for (const place of form.querySelectorAll("[data-age]")) {
        if (place.dataset.age === room.host && typeof room.age === "string") place.textContent = room.age;
      }
    }
    create.disabled = sent || Object.keys(answer.refused).length > 0 || answer.said.length > 0;
    summed();
  };
  const check = async () => {
    const mine = ++asked;
    const body = new URLSearchParams(new FormData(form)).toString();
    try {
      const answer = await fetch("/new/check", {
        method: "POST",
        headers: { "content-type": "application/x-www-form-urlencoded" },
        body,
        credentials: "same-origin",
      });
      if (answer.ok && mine === asked && !sent) shown(await answer.json());
    } catch {
      return;
    }
  };
  // What the phone's card says the form makes: its size, its repositories and whether it signs in to Claude.
  const summed = () => {
    if (!summary) return;
    const size = form.querySelector("input[name=size]:checked");
    const words = size?.closest("label")?.querySelector("b")?.textContent || "";
    const custom = ["cores", "memory", "disk"].map((name) => form.elements[name]?.value.trim()).filter(Boolean);
    const chosen = size?.value === "custom" ? custom.join(" · ") || "The host's settings" : words;
    const sized = held ? "its own size" : chosen;
    const repos = form.elements.repos.value.split(",").filter((name) => name.trim()).length;
    const fallback = `the default, ${form.dataset.default || ""}`;
    const listed = repos === 0 ? fallback : `${repos} ${repos === 1 ? "repository" : "repositories"}`;
    summary.textContent = [sized, listed, ...(form.elements.signin.checked ? ["signs in to Claude"] : [])].join(" · ");
  };
  const titled = () => {
    const name = form.elements.name.value.trim();
    create.textContent = name ? `Create ${name}` : "Create";
  };
  const synced = repositories(form, summed);
  const changed = () => {
    synced();
    summed();
    titled();
    clearTimeout(timer);
    if (!sent) timer = setTimeout(check, 300);
  };
  form.addEventListener("input", changed);
  form.addEventListener("submit", () => {
    synced();
    sent = true;
    clearTimeout(timer);
    asked += 1;
    create.disabled = true;
  });
  titled();
};

// A step's longest time drawn, in seconds, as runs.py's LONGEST: past it, no time.
const LONGEST = 1e9;
const ENDED = ["done", "bad", "skip"];
// What a step drawn as skipped says: that its run skipped it, or, by runs.py's steps(), that its run ended well and
// never began it.
const SKIPPED = "skipped";
const UNRUN = "not run";
// How long ago a run began, as the server says it (claude_vm/status/model.py's ago).
const since = (all) => {
  if (all >= 86400) return `${Math.floor(all / 86400)} d ago`;
  if (all >= 3600) return `${Math.floor(all / 3600)} h ago`;
  return all >= 60 ? `${Math.floor(all / 60)} m ago` : "just now";
};
const finite = (value) => (typeof value === "number" && Number.isFinite(value) ? value : null);
// The seconds a step took, by runs.py's steps(): its outcome's time less its first start's, rounded half up.
const seconds = (step) => {
  const { start, end } = step;
  if (!ENDED.includes(step.mark) || start === null || end === null || !(end - start >= 0 && end - start <= LONGEST)) {
    return null;
  }
  return Math.floor(end - start + 0.5);
};
// A label as the server's one_line draws it (claude_vm/text.py): escape sequences whole and control characters but
// tab and newline gone, each format or line separator character, tab and newline a space, runs of spaces one, at most
// TEXT_MOST characters, ending in "…" when cut.
const TEXT_MOST = 400;
const SEQUENCES =
  /(?:\x1b[\]PX^_]|[\x9d\x90\x98\x9e\x9f])[^\x07\x1b\x9c\n]*(?:\x07|\x1b\\|\x9c)?|(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]?|\x1b[ -/]*[0-~]?/g;
const oneLine = (text) => {
  const cleaned = text
    .replace(SEQUENCES, "")
    .replace(/[\x00-\x08\x0b-\x1f\x7f-\x9f]/g, "")
    .replace(/[\p{Cf}\p{Zl}\p{Zp}\t\n]/gu, " ")
    .replace(/ {2,}/g, " ")
    .trim();
  const each = Array.from(cleaned);
  return each.length <= TEXT_MOST ? cleaned : `${each.slice(0, TEXT_MOST - 1).join("").trimEnd()}…`;
};
const took = (all) => {
  if (all < 60) return `${all} s`;
  if (all < 3600) return `${Math.floor(all / 60)} min${all % 60 ? ` ${all % 60} s` : ""}`;
  const minutes = Math.floor(all / 60) % 60;
  return `${Math.floor(all / 3600)} h${minutes ? ` ${minutes} min` : ""}`;
};

// One run drawn into root, the server's first drawing taken up: its stream from 0, its steps by the server's rule,
// its sign-in card and its Ready cards. Gives back what stops it: its stream, timers and listeners all ended.
const runView = (run) => {
  const job = run.dataset.job;
  if (!JOB.test(job)) return () => {};
  const part = (id) => run.querySelector(`#${id}`);
  const steps = part("steps");
  const now = part("now");
  const next = part("next");
  const log = part("log");
  const live = part("live");
  const cancel = part("cancel");
  const pill = part("pill");
  const card = part("signin");
  const github = made("section", undefined, "card signcard");
  github.setAttribute("aria-live", "polite");
  github.hidden = true;
  card.after(github);
  const unstarted = part("unstarted");
  const started = part("started");
  const age = started?.dataset.age === undefined ? null : Number(started.dataset.age);
  const loaded = Date.now();
  const stages = new Map();
  const aborted = new AbortController();
  const timers = new Set();
  let state = run.dataset.state;
  let seq = 0;
  let quiet = () => Infinity;
  let source = null;
  let ended = !OPEN.includes(state) && state !== "cancelling";
  let stopped = false;
  let polling = null;
  let attempts = [];
  let read = false;
  let asked = false;
  const after = (delay, then) => {
    const timer = setTimeout(() => {
      timers.delete(timer);
      if (!stopped) then();
    }, delay);
    timers.add(timer);
    return timer;
  };

  // The age the server drew counted on by this browser's clock since, never the two clocks compared.
  const aged = () => {
    if (age !== null) started.textContent = `Started ${since(age + Math.max(0, Date.now() - loaded) / 1000)}`;
  };
  const readied = () => {
    if (!read) return;
    for (const ready of run.querySelectorAll("[data-ready]")) {
      const attempt = attempts.findLast((one) => one.machine === ready.dataset.ready);
      ready.hidden = !(state === "succeeded" && (!attempt || attempt.state === "signed_in"));
    }
  };
  const stated = (value) => {
    state = value;
    const [words, name] = STATES[value] || [value, "warn"];
    pill.textContent = words;
    pill.className = `pill ${name}`;
    cancel.hidden = !OPEN.includes(value);
    part("cancelline")?.toggleAttribute("hidden", !OPEN.includes(value));
    readied();
  };
  const awaited = () => {
    pill.textContent = "Waiting for you";
    pill.className = "pill warn";
    readied();
  };
  // The controller's own sign-in to GitHub, drawn from its renewal's or its check's events (§16.11): no attempt of
  // signins() is one.
  const signed = (data, text) => {
    asked = data.state === "waiting" && !ended;
    if (!text || (data.state === "waiting" && ended)) return;
    github.replaceChildren(made("h2", "The controller's GitHub sign-in"));
    github.hidden = false;
    const sentence = `${text[0].toUpperCase()}${text.slice(1)}${/[.]$/.test(text) ? "" : "."}`;
    if (data.state === "waiting") {
      awaited();
      const first = made("ol", undefined, "steps");
      first.append(made("li", "Open GitHub's page and sign in as yourself."), made("li", "Enter this code there."));
      github.append(first);
      if (DEVICE_CODE.test(data.code)) github.append(copy(data.code));
      if (data.page === DEVICE) {
        const link = made("a", "Open GitHub's page", "btn primary");
        link.href = DEVICE;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        const row = made("div", undefined, "row");
        row.append(link);
        github.append(row);
      } else {
        github.append(made("p", "The page this sign-in names is not GitHub's own: cancel this run.", "warnline bad"));
      }
      github.append(made("p", "The controller waits up to 15 minutes, and this card says when it is signed in.", "small muted"));
      return;
    }
    if (!ended) stated(state);
    github.append(made("p", sentence, data.state === "wanted" ? "warnline bad" : "okline"));
    if (data.state === "wanted") {
      const again = made("a", "Sign in at Credentials", "btn");
      again.href = "/credentials#github_login";
      github.append(again);
    }
  };
  const logged = (text) => {
    if (!text) return;
    const lines = `${log.textContent}${text}\n`.split("\n");
    log.textContent = lines.slice(Math.max(0, lines.length - LOG_MOST - 1)).join("\n");
  };
  const shown = (step) => {
    step.item.className = step.mark;
    for (const old of step.item.querySelectorAll("small, time")) old.remove();
    if (step.note) step.item.append(made("small", step.note));
    const lasted = seconds(step);
    if (lasted === null) return;
    const time = made("time", took(lasted));
    time.dateTime = `PT${lasted}S`;
    step.item.append(time);
  };
  const drawn = (event) => {
    const data = event.data || {};
    const text = typeof event.text === "string" ? event.text : "";
    if (event.kind === "run.declared") {
      steps.replaceChildren();
      stages.clear();
      if (unstarted) unstarted.hidden = true;
      for (const stage of Array.isArray(data.stages) ? data.stages : []) {
        if (typeof stage?.key !== "string" || stages.has(stage.key)) continue;
        const item = made("li", undefined, "todo");
        item.append(made("span", oneLine(typeof stage.label === "string" ? stage.label : stage.key)));
        stages.set(stage.key, { item, mark: "todo", note: "", started: false, start: null, end: null });
        steps.append(item);
      }
    } else if (event.kind === "stage") {
      const outcome = typeof data.outcome === "string" ? data.outcome : "";
      const step = stages.get(text);
      if (step && !outcome) {
        [step.mark, step.note] = ["now", ""];
        if (!step.started) [step.started, step.start] = [true, finite(event.time)];
      } else if (step) {
        step.mark = outcome === "failed" ? "bad" : outcome === SKIPPED ? "skip" : "done";
        step.note = outcome === SKIPPED ? SKIPPED : "";
        step.end = finite(event.time);
      }
      if (step) shown(step);
      if (outcome === "failed" && data.why) logged(`${text}: ${data.why}`);
    } else if (event.kind === "step" || event.kind === "waiting") {
      now.textContent = event.kind === "waiting" && text ? `Waiting: ${text}` : text;
      now.hidden = !text;
      if (event.kind === "step" && !data.stage) logged(event.machine ? `${event.machine}  ${text}` : text);
    } else if (event.kind === "report" || event.kind === "run.said") {
      logged(text);
    } else if (event.kind === "next" && text) {
      next.append(made("li", text));
      next.hidden = false;
    } else if (event.kind === "end" && !event.machine && typeof data.outcome === "string") {
      now.hidden = true;
      if (data.outcome === "failed" && text) logged(text);
      for (const step of data.outcome === "succeeded" ? stages.values() : []) {
        if (step.mark !== "todo") continue;
        [step.mark, step.note] = ["skip", UNRUN];
        shown(step);
      }
    } else if (event.kind === "signin") {
      logged(text);
      if (data.provider === "github") signed(data, text);
    }
  };
  const words = () => STATES[state]?.[0] || state;
  const close = () => {
    if (source) source.close();
    source = null;
  };
  const open = () => {
    close();
    if (stopped || (ended && seq > 0) || document.visibilityState === "hidden") return;
    source = new EventSource(`/jobs/${job}/events?after=${seq}`);
    quiet = heard(source, () => {
      live.textContent = `${words()} · updated just now`;
    });
    source.addEventListener("event", (message) => {
      const number = Number(message.lastEventId);
      if (!Number.isInteger(number) || number <= seq) return;
      seq = number;
      try {
        drawn(JSON.parse(message.data));
      } catch {
        return;
      }
    });
    source.addEventListener("end", (message) => {
      close();
      // shell.js counts the jobs running again at this event.
      if (!ended) document.dispatchEvent(new Event("runended"));
      ended = true;
      if (asked) [asked, github.hidden] = [false, true];
      try {
        const data = JSON.parse(message.data);
        if (typeof data.state === "string") stated(data.state);
        if (unstarted) unstarted.hidden = !(data.state === "cancelled" && seq === 0);
      } catch {
        return;
      }
      live.textContent = words();
      signins();
    });
    source.addEventListener("error", () => {
      close();
      if (!ended) after(AGAIN, open);
    });
  };
  const stale = () => !ended && quiet() > STALE;
  const ticking = setInterval(() => {
    if (document.visibilityState === "hidden") return;
    aged();
    if (ended) return;
    if (stale()) open();
    else live.textContent = `${words()} · updated ${Math.round(quiet() / 1000)} s ago`;
  }, LOOK);
  const listening = { signal: aborted.signal };
  document.addEventListener(
    "visibilitychange",
    () => {
      if (document.visibilityState === "hidden") {
        close();
        return;
      }
      aged();
      if (!source || stale()) open();
    },
    listening,
  );
  window.addEventListener(
    "pageshow",
    () => {
      if (stale()) open();
    },
    listening,
  );
  cancel.addEventListener("click", async () => {
    cancel.disabled = true;
    const answer = await call(run.dataset.cancel, { id: job });
    cancel.disabled = false;
    if (stopped) return;
    if (answer.error) live.textContent = said(answer, "The run was not stopped.");
    else stated("cancelling");
  });

  const later = (delay) => {
    clearTimeout(polling);
    timers.delete(polling);
    polling = after(delay, signins);
  };
  const ending = (attempt, words) => {
    card.append(made("p", words, "warnline bad"));
    if (attempt.offered) {
      const again = made("button", "Start a new sign-in", "btn primary");
      again.type = "button";
      again.addEventListener("click", async () => {
        again.disabled = true;
        const answer = await call(run.dataset.start, { machine: attempt.machine, request_id: request() });
        if (stopped) return;
        if (answer.error) {
          again.disabled = false;
          card.append(made("p", said(answer, "No sign-in was started."), "warnline bad"));
          return;
        }
        later(0);
      });
      card.append(again);
    }
  };
  const waiting = (attempt, paste) => {
    const first = made("ol", undefined, "steps");
    first.append(made("li", "Open the sign-in page and sign in."));
    first.append(made("li", "Paste the code Claude shows."));
    card.append(first);
    const label = made("label", undefined, "field");
    label.append(made("span", "Code"));
    const field = made("input");
    field.type = "text";
    field.autocomplete = "one-time-code";
    field.setAttribute("autocapitalize", "off");
    field.setAttribute("autocorrect", "off");
    field.spellcheck = false;
    field.placeholder = "Paste the code";
    label.append(field);
    card.append(label);
    const told = made("p", "", "warnline bad");
    told.hidden = true;
    // On a phone the bar sticks above the tabs and holds Send code once the field has text, else the sign-in's link.
    const bar = made("div", undefined, "row signbar");
    if (PAGE.test(attempt.page)) {
      const link = made("a", "Open claude.ai sign-in", "btn primary opens");
      link.href = attempt.page;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      bar.append(link);
    } else {
      bar.append(made("p", "Claude's sign-in page is not ready yet.", "small muted opens"));
    }
    const send = made("button", "Send code", "btn primary sends");
    send.type = "button";
    const skip = made("a", "Sign in later", "btn ghost");
    skip.href = "/";
    bar.append(send, skip);
    field.addEventListener("input", () => bar.toggleAttribute("data-typed", field.value.trim() !== ""));
    card.append(bar, told);
    if (paste) card.append(made("p", `Paste the code within ${paste} of Claude showing it.`, "small"));
    const left = attempt.left === null ? "" : ` This link works for ${Math.max(1, Math.ceil(attempt.left / 60))} more min.`;
    card.append(
      made(
        "p",
        `Every signed-in device shows this card; the first code sent is used. The code goes to ${attempt.machine} once and is kept nowhere.${left}`,
        "small muted",
      ),
    );
    send.addEventListener("click", async () => {
      const code = field.value.trim();
      if (!CODE.test(code)) {
        told.textContent = NOT_A_CODE;
        told.hidden = false;
        return;
      }
      send.disabled = true;
      field.value = "";
      bar.removeAttribute("data-typed");
      field.blur();
      const answer = await call(run.dataset.complete, { attempt: attempt.attempt, code, request_id: request() });
      if (stopped) return;
      if (answer.error) {
        send.disabled = false;
        told.textContent = said(answer, "The code was not sent.");
        told.hidden = false;
        field.focus();
        return;
      }
      later(0);
    });
  };
  const drawnAttempt = (attempt, paste) => {
    const head = made("div", undefined, "row");
    head.append(made("h2", `Sign ${attempt.machine} in to Claude`));
    card.append(head);
    if (attempt.state === "waiting") waiting(attempt, paste);
    else if (attempt.state === "starting") card.append(made("p", `Starting the sign-in on ${attempt.machine}…`, "small muted"));
    else if (attempt.state === "completing") card.append(made("p", `Sending the code to ${attempt.machine}…`, "small muted"));
    else if (attempt.state === "signed_in") card.append(made("p", `${attempt.machine} is signed in to Claude.`, "okline"));
    else if (attempt.state === "expired") ending(attempt, "This sign-in's link has ended, and no code was sent.");
    else if (attempt.state === "failed") {
      ending(
        attempt,
        attempt.said
          ? `The sign-in failed. Claude said: “${attempt.said}”`
          : attempt.ended
            ? `The sign-in ended: its job ended ${attempt.ended} before Claude answered.`
            : "The sign-in failed.",
      );
    } else if (attempt.state === "finding") card.append(made("p", attempt.said, "small muted"));
    else if (attempt.state === "unstarted") card.append(made("p", attempt.said, "warnline bad"));
    else ending(attempt, attempt.said ? `This sign-in has ended. Claude said: “${attempt.said}”` : "This sign-in has ended.");
    if (attempt.login && !["signed_in", "finding"].includes(attempt.state)) card.append(copy(attempt.login));
  };
  let looked = 0;
  async function signins() {
    let answer;
    try {
      const got = await fetch(`/runs/${job}/signins`, { credentials: "same-origin" });
      if (stopped || !got.ok) return;
      answer = await got.json();
    } catch {
      later(WAITING);
      return;
    }
    if (stopped) return;
    attempts = Array.isArray(answer.attempts) ? answer.attempts : [];
    read = true;
    const active = document.activeElement;
    const typing = card.contains(active) && active.tagName === "INPUT";
    if (!typing) {
      card.replaceChildren();
      for (const attempt of attempts) drawnAttempt(attempt, answer.paste);
      card.hidden = attempts.length === 0;
    }
    if (asked || attempts.some((attempt) => attempt.state === "waiting")) {
      awaited();
    } else {
      stated(state);
    }
    const moving = attempts.some((attempt) => ["starting", "completing", "finding"].includes(attempt.state));
    looked += 1;
    if (moving || (attempts.length === 0 && state === "succeeded" && looked < 15)) later(SOON);
    else if (attempts.some((attempt) => attempt.state === "waiting")) later(WAITING);
  }
  open();
  signins();
  return () => {
    stopped = true;
    close();
    clearInterval(ticking);
    for (const timer of timers) clearTimeout(timer);
    timers.clear();
    aborted.abort();
  };
};

// The Runs list: from 1024 px, with a script, a row chosen opens its run in the pane beside the list, cloned from the
// page's own template, one at a time: the run before is stopped first, its stream closed. Narrower, a row is a link.
const runsList = (split) => {
  const pane = byId("pane");
  const shape = byId("runview");
  const wide = window.matchMedia("(min-width: 1024px)");
  let stop = null;
  const cleared = () => {
    if (stop) stop();
    stop = null;
    pane.replaceChildren();
    pane.hidden = true;
    split.removeAttribute("data-paned");
    for (const row of split.querySelectorAll("a[data-job][aria-current]")) row.removeAttribute("aria-current");
  };
  split.addEventListener("click", (event) => {
    const row = event.target.closest("a[data-job]");
    if (!row || !wide.matches || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      return;
    }
    if (!JOB.test(row.dataset.job)) return;
    event.preventDefault();
    cleared();
    row.setAttribute("aria-current", "true");
    const drawn = shape.content.cloneNode(true);
    const run = drawn.querySelector("#run");
    run.dataset.job = row.dataset.job;
    run.dataset.state = row.dataset.state;
    drawn.querySelector("#title").textContent = row.querySelector(".runtitle")?.textContent || "Run";
    const lines = { followline: row.dataset.follow, cancelline: row.dataset.cancel };
    for (const [id, line] of Object.entries(lines)) {
      const place = drawn.querySelector(`#${id}`);
      const code = place?.tagName === "CODE" ? place : place?.querySelector("code");
      if (code) code.textContent = line || "";
      const button = code?.parentElement.querySelector("button[data-copy]");
      if (button) button.dataset.copy = line || "";
    }
    for (const button of drawn.querySelectorAll("button[data-copy]")) {
      button.addEventListener("click", () => navigator.clipboard.writeText(button.dataset.copy));
    }
    const whole = made("a", "Open the run's page", "small");
    whole.href = row.href;
    pane.replaceChildren(whole, drawn);
    pane.hidden = false;
    split.setAttribute("data-paned", "");
    stop = runView(run);
  });
  wide.addEventListener("change", () => {
    if (!wide.matches) cleared();
  });
};

const form = byId("new");
if (form) newForm(form);
const run = byId("run");
if (run) runView(run);
const split = byId("split");
if (split) runsList(split);
