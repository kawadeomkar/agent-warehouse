const STALE = 35000;
const LOOK = 5000;
const AGAIN = 3000;
const SOON = 2000;
const WAITING = 5000;
const LOG_MOST = 200;
const JOB = /^[0-9a-f]{16}$/;
const PAGE = /^https:\/\/(claude[.]com\/cai|claude[.]ai)\/oauth\/authorize[?][!-~]+$/;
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

const newForm = (form) => {
  const line = byId("line");
  const copyline = byId("copyline");
  const create = byId("create");
  const hints = new Map([...form.querySelectorAll("small[data-for]")].map((small) => [small.dataset.for, small.textContent]));
  let asked = 0;
  let timer;
  const shown = (answer) => {
    line.textContent = answer.line;
    copyline.dataset.copy = answer.line;
    for (const small of form.querySelectorAll("small[data-for]")) {
      const refused = answer.refused[small.dataset.for];
      small.textContent = refused || hints.get(small.dataset.for);
      small.classList.toggle("err", Boolean(refused));
      form.elements[small.dataset.for]?.classList.toggle("bad", Boolean(refused));
    }
    const whole = byId("said");
    whole.textContent = answer.said.join(" ");
    whole.hidden = answer.said.length === 0;
    create.disabled = Object.keys(answer.refused).length > 0 || answer.said.length > 0;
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
      if (answer.ok && mine === asked) shown(await answer.json());
    } catch {
      return;
    }
  };
  const named = () => {
    const name = form.elements.name.value.trim();
    create.textContent = name ? `Create ${name}` : "Create";
  };
  form.addEventListener("input", () => {
    named();
    clearTimeout(timer);
    timer = setTimeout(check, 300);
  });
  form.addEventListener("submit", () => {
    create.disabled = true;
  });
  named();
};

const runView = (run) => {
  const job = run.dataset.job;
  if (!JOB.test(job)) return;
  const steps = byId("steps");
  const now = byId("now");
  const next = byId("next");
  const log = byId("log");
  const live = byId("live");
  const cancel = byId("cancel");
  const pill = byId("pill");
  const title = byId("title");
  const card = byId("signin");
  const stages = new Map();
  let state = run.dataset.state;
  let seq = 0;
  let last = 0;
  let source = null;
  let ended = !OPEN.includes(state) && state !== "cancelling";
  let polling = null;

  const stated = (value) => {
    state = value;
    const [words, name] = STATES[value] || [value, "warn"];
    pill.textContent = words;
    pill.className = `pill ${name}`;
    cancel.hidden = !OPEN.includes(value);
    byId("cancelline")?.toggleAttribute("hidden", !OPEN.includes(value));
  };
  const logged = (text) => {
    if (!text) return;
    const lines = `${log.textContent}${text}\n`.split("\n");
    log.textContent = lines.slice(Math.max(0, lines.length - LOG_MOST - 1)).join("\n");
  };
  const marked = (key, mark) => {
    const step = stages.get(key);
    if (step) step.className = mark;
  };
  const drawn = (event) => {
    const data = event.data || {};
    const text = typeof event.text === "string" ? event.text : "";
    if (event.kind === "run.declared") {
      if (typeof data.title === "string" && data.title) title.textContent = data.title;
      steps.replaceChildren();
      stages.clear();
      for (const stage of Array.isArray(data.stages) ? data.stages : []) {
        if (typeof stage?.key !== "string") continue;
        const item = made("li", typeof stage.label === "string" ? stage.label : stage.key, "todo");
        stages.set(stage.key, item);
        steps.append(item);
      }
    } else if (event.kind === "stage") {
      const outcome = data.outcome;
      marked(text, !outcome ? "now" : outcome === "failed" ? "bad" : outcome === "skipped" ? "skip" : "done");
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
    } else if (event.kind === "signin") {
      logged(text);
    }
  };
  const heard = () => {
    last = Date.now();
    live.textContent = "Live · updated just now";
  };
  const close = () => {
    if (source) source.close();
    source = null;
  };
  const open = () => {
    close();
    if ((ended && seq > 0) || document.visibilityState === "hidden") return;
    last = Date.now();
    source = new EventSource(`/jobs/${job}/events?after=${seq}`);
    source.addEventListener("event", (message) => {
      heard();
      const number = Number(message.lastEventId);
      if (!Number.isInteger(number) || number <= seq) return;
      seq = number;
      try {
        drawn(JSON.parse(message.data));
      } catch {
        return;
      }
    });
    source.addEventListener("hb", heard);
    source.addEventListener("end", (message) => {
      heard();
      close();
      ended = true;
      try {
        const data = JSON.parse(message.data);
        if (typeof data.state === "string") stated(data.state);
      } catch {
        return;
      }
      live.textContent = STATES[state]?.[0] || state;
      signins();
    });
    source.addEventListener("error", () => {
      close();
      if (!ended) setTimeout(open, AGAIN);
    });
  };
  const stale = () => !ended && Date.now() - last > STALE;
  setInterval(() => {
    if (ended || document.visibilityState === "hidden") return;
    if (stale()) open();
    else live.textContent = `Live · updated ${Math.round((Date.now() - last) / 1000)} s ago`;
  }, LOOK);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") close();
    else if (!source || stale()) open();
  });
  window.addEventListener("pageshow", () => {
    if (stale()) open();
  });
  cancel.addEventListener("click", async () => {
    cancel.disabled = true;
    const answer = await call(run.dataset.cancel, { id: job });
    cancel.disabled = false;
    if (answer.error) live.textContent = said(answer, "The run was not stopped.");
    else stated("cancelling");
  });

  const later = (delay) => {
    clearTimeout(polling);
    polling = setTimeout(signins, delay);
  };
  const ending = (attempt, words) => {
    card.append(made("p", words, "warnline bad"));
    if (attempt.offered) {
      const again = made("button", "Start a new sign-in", "btn primary");
      again.type = "button";
      again.addEventListener("click", async () => {
        again.disabled = true;
        const answer = await call(run.dataset.start, { machine: attempt.machine, request_id: request() });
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
    card.append(first);
    if (PAGE.test(attempt.page)) {
      const link = made("a", "Open claude.ai sign-in", "btn primary");
      link.href = attempt.page;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      card.append(link);
    } else {
      card.append(made("p", "Claude's sign-in page is not ready yet.", "small muted"));
    }
    const second = made("ol", undefined, "steps");
    second.start = 2;
    second.append(made("li", "Paste the code Claude shows."));
    card.append(second);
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
    const row = made("div", undefined, "row spread stretch");
    const send = made("button", "Send code", "btn primary");
    send.type = "button";
    const skip = made("a", "Sign in later", "btn ghost");
    skip.href = "/";
    row.append(send, skip);
    card.append(row, told);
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
      field.blur();
      const answer = await call(run.dataset.complete, { attempt: attempt.attempt, code, request_id: request() });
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
  const ready = (attempt) => {
    card.append(made("p", `${attempt.machine} is signed in to Claude.`, "okline"));
    if (attempt.code) {
      card.append(made("span", "On your computer, in your editor:", "small"));
      card.append(copy(attempt.code));
    }
  };
  const drawnAttempt = (attempt, paste) => {
    const head = made("div", undefined, "row");
    head.append(made("h2", `Sign ${attempt.machine} in to Claude`));
    card.append(head);
    if (attempt.state === "waiting") waiting(attempt, paste);
    else if (attempt.state === "starting") card.append(made("p", `Starting the sign-in on ${attempt.machine}…`, "small muted"));
    else if (attempt.state === "completing") card.append(made("p", `Sending the code to ${attempt.machine}…`, "small muted"));
    else if (attempt.state === "signed_in") ready(attempt);
    else if (attempt.state === "expired") ending(attempt, "This sign-in's link has ended, and no code was sent.");
    else if (attempt.state === "finding") card.append(made("p", attempt.said, "small muted"));
    else if (attempt.state === "unstarted") card.append(made("p", attempt.said, "warnline bad"));
    else ending(attempt, attempt.said ? `This sign-in has ended. Claude said: “${attempt.said}”` : "This sign-in has ended.");
    if (attempt.login && !["signed_in", "finding"].includes(attempt.state)) card.append(copy(attempt.login));
  };
  let looked = 0;
  async function signins() {
    let answer;
    try {
      const got = await fetch(`/runs/${job}/signins`, { credentials: "same-origin" });
      if (!got.ok) return;
      answer = await got.json();
    } catch {
      later(WAITING);
      return;
    }
    const attempts = Array.isArray(answer.attempts) ? answer.attempts : [];
    const active = document.activeElement;
    const typing = card.contains(active) && active.tagName === "INPUT";
    if (!typing) {
      card.replaceChildren();
      for (const attempt of attempts) drawnAttempt(attempt, answer.paste);
      card.hidden = attempts.length === 0;
    }
    if (attempts.some((attempt) => attempt.state === "waiting")) {
      pill.textContent = "Waiting for you";
      pill.className = "pill warn";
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
};

const form = byId("new");
if (form) newForm(form);
const run = byId("run");
if (run) runView(run);
