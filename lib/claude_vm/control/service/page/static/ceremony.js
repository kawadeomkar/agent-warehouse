const bytes = (text) => {
  const plain = atob(text.replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(plain, (c) => c.charCodeAt(0));
};
const text = (buffer) =>
  btoa(String.fromCharCode(...new Uint8Array(buffer))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const byId = (id) => document.getElementById(id);

const asked = (options) => ({
  ...options,
  challenge: bytes(options.challenge),
  allowCredentials: (options.allowCredentials || []).map((one) => ({ ...one, id: bytes(one.id) })),
});
const made = (options) => ({
  ...options,
  challenge: bytes(options.challenge),
  user: { ...options.user, id: bytes(options.user.id) },
  excludeCredentials: (options.excludeCredentials || []).map((one) => ({ ...one, id: bytes(one.id) })),
});

const said = (credential) => {
  const answer = credential.response;
  const response = { clientDataJSON: text(answer.clientDataJSON) };
  if (answer.attestationObject) {
    response.attestationObject = text(answer.attestationObject);
  } else {
    response.authenticatorData = text(answer.authenticatorData);
    response.signature = text(answer.signature);
    if (answer.userHandle) response.userHandle = text(answer.userHandle);
  }
  return JSON.stringify({
    id: credential.id,
    rawId: text(credential.rawId),
    type: credential.type,
    response,
    clientExtensionResults: credential.getClientExtensionResults(),
  });
};

const post = async (path, body) => {
  const answer = await fetch(path, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
    credentials: "same-origin",
  });
  if (!answer.ok) return { error: { message: "the page refused this request" } };
  return answer.json();
};

const show = (id, message) => {
  const where = byId(id);
  if (!where) return;
  where.textContent = message;
  where.hidden = false;
};

const signed = async (path, extra) => {
  const begun = await post(`${path}/begin`, {});
  if (begun.error) return begun;
  const credential = await navigator.credentials.get({ publicKey: asked(begun.result.publicKey) });
  return post(path === "/signin" ? "/signin/done" : path, {
    ceremony: begun.result.ceremony,
    response: said(credential),
    ...extra(),
  });
};

const signin = () => {
  byId("go")?.addEventListener("click", async () => {
    try {
      const answer = await signed("/signin", () => ({}));
      if (answer.error) return show("said", answer.error.message);
      location.assign(/^#\/approvals\/[0-9a-f]{32}$/.test(location.hash) ? location.hash.slice(1) : "/");
    } catch (failure) {
      show("said", `The passkey was not used: ${failure.name}.`);
    }
  });
};

const unlock = () => {
  byId("go")?.addEventListener("click", async () => {
    const field = byId("passphrase");
    try {
      const answer = await signed("/unlock", () => ({ passphrase: field.value }));
      field.value = "";
      if (answer.error) return show("said", answer.error.message);
      byId("said").hidden = true;
      byId("done").hidden = false;
    } catch (failure) {
      field.value = "";
      show("said", `The passkey was not used: ${failure.name}.`);
    }
  });
};

const HELD =
  "The place you chose to keep the passkey holds one for this controller already. " +
  "Choose another place (this device itself, another password manager or a security key) and try again.";

const enrol = async () => {
  const link = location.hash.slice(1);
  history.replaceState(null, "", location.pathname);
  let opened = null;
  const over = (message, again = false) => {
    byId("compare").hidden = true;
    byId("over").hidden = false;
    byId("again").hidden = !again;
    byId("fresh").hidden = again;
    show("said", message);
  };
  const begin = async () => {
    opened = await post("/enrol/begin", { link });
    if (opened.error) return over(opened.error.message);
    byId("code").textContent = opened.result.code;
    byId("ends").textContent = String(Math.max(0, Math.round((opened.result.expires_at * 1000 - Date.now()) / 60000)));
    byId("over").hidden = true;
    byId("compare").hidden = false;
  };
  byId("differs").addEventListener("click", async () => {
    await post("/enrol/end", { link });
    over("The link is ended. Nothing was saved.");
  });
  byId("same").addEventListener("click", async () => {
    try {
      const credential = await navigator.credentials.create({ publicKey: made(opened.result.publicKey) });
      const answer = await post("/enrol/done", {
        link,
        registration: opened.result.registration,
        response: said(credential),
      });
      if (answer.error) return over(answer.error.message);
      byId("compare").hidden = true;
      byId("saved").hidden = false;
    } catch (failure) {
      over(failure.name === "InvalidStateError" ? HELD : `The passkey was not made: ${failure.name}.`, true);
    }
  });
  byId("again").addEventListener("click", begin);
  await begin();
};

const join = async () => {
  const link = location.hash.slice(1);
  history.replaceState(null, "", location.pathname);
  const opened = await post("open", { link });
  if (!opened.error) return location.replace(opened.result.link);
  byId("joining").hidden = true;
  byId("over").hidden = false;
  show("said", opened.error.message);
};

const drawn = (rows) => {
  const ns = "http://www.w3.org/2000/svg";
  const code = document.createElementNS(ns, "svg");
  code.setAttribute("viewBox", `0 0 ${rows.length} ${rows.length}`);
  code.setAttribute("class", "qr");
  rows.forEach((row, y) =>
    [...row].forEach((bit, x) => {
      if (bit !== "1") return;
      const cell = document.createElementNS(ns, "rect");
      for (const [name, value] of [["x", x], ["y", y], ["width", 1], ["height", 1]]) cell.setAttribute(name, value);
      code.append(cell);
    }),
  );
  byId("added-qr").replaceChildren(code);
};

const JOINING = {
  phone: "open this link on the new phone, or scan the code with it, once, within ten minutes",
  computer: "run aw control --join with this link on the new computer, once, within ten minutes",
};

const call = (method, body) => post(`/call/${method}`, body);

const LOST = "Approved; the controller's answer was lost: what it did is not known here.";

const acted = async (method, given, waiting) => {
  const request = { ...given, request_id: crypto.randomUUID() };
  const first = await call(method, request);
  if (first.error?.data?.code !== "approval.required") return first;
  const approval = first.error.data.approval;
  const shown = await call("approval.get", { approval });
  if (shown.error) return shown;
  const credential = await navigator.credentials.get({ publicKey: asked(shown.result.publicKey) });
  const approved = await call("approval.approve", { approval, response: said(credential) });
  if (approved.error || approved.result.state !== "approved") return approved;
  if (waiting) show("acted", waiting);
  try {
    return await call(method, request);
  } catch {
    return { error: { message: LOST } };
  }
};

const refused = (error) => (error.data?.said ? `${error.message}: ${error.data.said}` : error.message);

const token = (pasted) => pasted.trim().split("#").pop();

const control = () => {
  const done = (message, reload) => {
    byId("said").hidden = true;
    show("acted", message);
    if (reload) setTimeout(() => location.reload(), 1500);
  };
  const failed = (error) => {
    byId("acted").hidden = true;
    show("said", refused(error));
  };
  const enrol = byId("enrol");
  enrol.addEventListener("submit", async (event) => {
    event.preventDefault();
    const given = new FormData(enrol);
    const answer = await call("device.enrol", { token: token(String(given.get("link"))), key: given.get("key") });
    if (answer.error) return failed(answer.error);
    done(`${answer.result.device} is enrolled.`, true);
  });
  const added = (result) => {
    byId("added-device").textContent = result.device;
    byId("added").hidden = false;
    const joining = JOINING[result.kind];
    const keyed = result.kind !== "passkey" && !joining;
    byId("added-line").hidden = keyed;
    byId("added-qr").hidden = !joining;
    if (joining) drawn(result.qr);
    if (keyed) {
      byId("added-where").textContent = "paste its SSH public key below within ten minutes";
      enrol.elements.link.value = result.token;
      return;
    }
    byId("added-where").textContent = joining || "open this link in this device's browser within ten minutes";
    byId("added-link").textContent = result.link;
    byId("added-copy").dataset.copy = result.link;
    byId("added-code").textContent = result.code;
  };
  for (const form of document.querySelectorAll("form.act[data-method]")) {
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const method = form.dataset.method;
      try {
        const given = Object.fromEntries(new FormData(form));
        if (method === "device.add" && !given.name) delete given.name;
        const answer = await acted(method, given, form.dataset.wait);
        if (answer.error) return failed(answer.error);
        if (method === "device.add") return added(answer.result);
        done(form.dataset.done || "Done.", !form.dataset.done);
      } catch (failure) {
        show("said", `The passkey was not used: ${failure.name}.`);
      }
    });
  }
};

const folded = (text) => {
  const parts = text.split(",");
  if (parts.length > 1 && parts[parts.length - 1] === "") parts.pop();
  return new Set(parts.map((one) => one.replace(/_/g, "-")));
};
const differs = (typed, names) => {
  const given = folded(typed);
  const known = folded(names);
  const extra = [...given].filter((one) => !known.has(one)).sort();
  if (extra.length) return `“${extra[0]}” is not one of the names.`;
  const missing = [...known].filter((one) => !given.has(one)).sort();
  return missing.length ? `“${missing[0]}” is not typed.` : "";
};

const typedNames = (go) => {
  const field = byId("typed");
  if (!field) return null;
  const hint = byId("differs");
  const first = hint.textContent;
  field.addEventListener("input", () => {
    const wrong = field.value ? differs(field.value, field.dataset.names) : "";
    go.disabled = !field.value || wrong !== "";
    hint.textContent = wrong || first;
  });
  return field;
};

const deletion = () => {
  const go = byId("go");
  if (go) typedNames(go);
};

const approve = () => {
  const go = byId("go");
  if (!go) return;
  const field = typedNames(go);
  go.addEventListener("click", async () => {
    const approval = go.dataset.approval;
    try {
      const given = await post("/call/approval.get", { approval });
      if (given.error) return show("said", given.error.message);
      const credential = await navigator.credentials.get({ publicKey: asked(given.result.publicKey) });
      const body = { approval, response: said(credential) };
      if (field) body.confirm = field.value;
      const answer = await post("/call/approval.approve", body);
      if (answer.error) return show("said", answer.error.message);
      byId("said").hidden = true;
      go.disabled = true;
      for (const refuse of document.querySelectorAll('button[form="refusing"]')) refuse.disabled = true;
      const job = answer.result.id;
      show("done", job ? `Approved: job ${job} runs.` : "Approved.");
    } catch (failure) {
      show("said", `The passkey was not used: ${failure.name}.`);
    }
  });
};

const copies = () => {
  for (const button of document.querySelectorAll("button[data-copy]")) {
    button.addEventListener("click", () =>
      navigator.clipboard.writeText(button.dataset.copy).then(
        () => button.dispatchEvent(new Event("copied", { bubbles: true })),
        () => button.dispatchEvent(new Event("uncopied", { bubbles: true })),
      ),
    );
  }
};

const fresh = () => crypto.randomUUID().replaceAll("-", "");

const scripted = async (path, data) => {
  const answer = await fetch(path, {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded", accept: "application/json" },
    body: new URLSearchParams(data).toString(),
    credentials: "same-origin",
  });
  if (answer.headers.get("content-type") !== "application/json") return { said: "the page refused this request" };
  return answer.json();
};

const sent = (form, submitter, request, held) => {
  const data = new FormData(form, submitter);
  if (data.has("request_id")) data.set("request_id", request);
  if (held) {
    data.delete(held);
    data.set("do", "ask");
  }
  return scripted(form.action, data);
};

const went = (go) => {
  const target = new URL(go, location.href);
  if (target.pathname !== location.pathname) return location.assign(target);
  location.hash = target.hash;
  location.reload();
};

const shownLine = (box, line, whole) => {
  box.querySelector("code").textContent = line;
  const copy = box.querySelector("button");
  copy.dataset.copy = line;
  copy.hidden = !whole;
};

const answered = (form, answer) => {
  const ran = form.querySelector(".ran");
  shownLine(ran, answer.ran, answer.whole);
  ran.hidden = false;
  const drawn = form.querySelector(".answer");
  drawn.textContent = answer.answer;
  drawn.hidden = false;
};

const kept = (form) => {
  form.reset();
  const pill = form.closest(".item")?.querySelector(".pill");
  if (!pill) return;
  pill.textContent = "Set";
  pill.className = "pill ok";
};

const JOB = /^[0-9a-f]{16}$/;

const asks = () => {
  for (const form of document.querySelectorAll("form.asks")) {
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const told = form.querySelector(".said");
      const tell = (message) => {
        told.textContent = message;
        told.hidden = false;
      };
      const request = fresh();
      let used = false;
      try {
        let answer = await sent(form, event.submitter, request, form.dataset.held);
        if (answer.approval) {
          tell(answer.said);
          const shown = await call("approval.get", { approval: answer.approval });
          if (shown.error) return tell(refused(shown.error));
          const credential = await navigator.credentials.get({ publicKey: asked(shown.result.publicKey) });
          used = true;
          const approved = await call("approval.approve", { approval: answer.approval, response: said(credential) });
          if (approved.error) return tell(refused(approved.error));
          if (JOB.test(approved.result.id ?? "")) return location.assign(`/runs/${approved.result.id}`);
          if (approved.result.state !== "approved") return tell(`The approval is ${approved.result.state}.`);
          answer = await sent(form, event.submitter, request, null);
        }
        if (answer.go) return went(answer.go);
        if (typeof answer.answer === "string") return answered(form, answer);
        if (answer.kept) kept(form);
        tell(answer.said || "The controller did not answer.");
      } catch (failure) {
        tell(used ? LOST : `The passkey was not used: ${failure.name}.`);
      }
    });
  }
};

const lined = () => {
  for (const form of document.querySelectorAll("form.lined")) {
    const box = form.querySelector(".filled");
    form.addEventListener("input", async () => {
      const data = new FormData(form);
      data.delete("request_id");
      const answer = await scripted(`${form.action}/line`, data);
      if (typeof answer.line === "string") shownLine(box, answer.line, answer.whole);
    });
  }
};

const WORKER = "/static/sw.js";
const worker = () => {
  if (!("serviceWorker" in navigator) || location.pathname.startsWith("/join/")) return;
  const policy = window.trustedTypes?.createPolicy("page-worker", {
    createScriptURL: (url) => {
      if (url !== WORKER) throw new TypeError(`no worker but ${WORKER}`);
      return url;
    },
  });
  navigator.serviceWorker.register(policy ? policy.createScriptURL(WORKER) : WORKER, { scope: "/" }).catch(() => {});
};

worker();
copies();
asks();
lined();
const ceremony = document.body.dataset.ceremony;
if (ceremony === "signin") signin();
if (ceremony === "unlock") unlock();
if (ceremony === "enrol") enrol();
if (ceremony === "control") control();
if (ceremony === "delete") deletion();
if (ceremony === "approve") approve();
if (ceremony === "join") join();
