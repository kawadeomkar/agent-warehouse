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
      location.assign("/");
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

const enrol = async () => {
  const link = location.hash.slice(1);
  history.replaceState(null, "", location.pathname);
  const over = (message) => {
    byId("compare").hidden = true;
    byId("over").hidden = false;
    show("said", message);
  };
  const opened = await post("/enrol/begin", { link });
  if (opened.error) return over(opened.error.message);
  byId("code").textContent = opened.result.code;
  byId("ends").textContent = String(Math.max(0, Math.round((opened.result.expires_at * 1000 - Date.now()) / 60000)));
  byId("compare").hidden = false;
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
      over(`The passkey was not made: ${failure.name}.`);
    }
  });
};

const call = (method, body) => post(`/call/${method}`, body);

const acted = async (method, given) => {
  const request = { ...given, request_id: crypto.randomUUID() };
  const first = await call(method, request);
  if (first.error?.data?.code !== "approval.required") return first;
  const approval = first.error.data.approval;
  const shown = await call("approval.get", { approval });
  if (shown.error) return shown;
  const credential = await navigator.credentials.get({ publicKey: asked(shown.result.publicKey) });
  const approved = await call("approval.approve", { approval, response: said(credential) });
  if (approved.error || approved.result.state !== "approved") return approved;
  return call(method, request);
};

const WHERE = {
  passkey: "open this link in this device's browser within ten minutes, and make the passkey there",
  computer: "within ten minutes, enrol the computer below by its SSH public key",
  agent: "within ten minutes, enrol the agent below by its SSH public key",
  editor: "within ten minutes, enrol the editor below by its SSH public key",
};

const control = () => {
  const done = (message, reload) => {
    byId("said").hidden = true;
    show("acted", message);
    if (reload) setTimeout(() => location.reload(), 1500);
  };
  const added = (result) => {
    byId("added-device").textContent = result.device;
    byId("added-where").textContent = WHERE[result.kind] || "";
    byId("added-link").textContent = result.link;
    byId("added-copy").dataset.copy = result.link;
    byId("added-code").textContent = result.code;
    byId("added").hidden = false;
    const enrol = byId("enrol");
    enrol.hidden = result.kind === "passkey";
    enrol.onsubmit = async (event) => {
      event.preventDefault();
      const answer = await call("device.enrol", { token: result.token, key: new FormData(enrol).get("key") });
      if (answer.error) return show("said", answer.error.message);
      done(`${answer.result.device} is enrolled.`, true);
    };
  };
  for (const form of document.querySelectorAll("form.act")) {
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const method = form.dataset.method;
      try {
        const answer = await acted(method, Object.fromEntries(new FormData(form)));
        if (answer.error) return show("said", answer.error.message);
        if (method === "device.add") return added(answer.result);
        done(form.dataset.done || "Done.", !form.dataset.done);
      } catch (failure) {
        show("said", `The passkey was not used: ${failure.name}.`);
      }
    });
  }
};

const copies = () => {
  for (const button of document.querySelectorAll("button[data-copy]")) {
    button.addEventListener("click", () => navigator.clipboard.writeText(button.dataset.copy));
  }
};

copies();
const ceremony = document.body.dataset.ceremony;
if (ceremony === "signin") signin();
if (ceremony === "unlock") unlock();
if (ceremony === "enrol") enrol();
if (ceremony === "control") control();
