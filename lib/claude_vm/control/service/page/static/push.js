const form = document.querySelector("form[data-push]");
const said = document.getElementById("push-said");
const REFUSED = "Notifications are not allowed for this page: allow them in the system's settings, then turn them on again.";
const UNMADE = "This device made no subscription: open the page from the Home Screen and try again.";

const told = (text) => {
  said.textContent = text;
  said.hidden = false;
};

const unsubscribed = async () => {
  const registration = window.pushManager ? null : await navigator.serviceWorker.getRegistration().catch(() => null);
  const manager = window.pushManager || (registration && registration.pushManager);
  const made = manager ? await manager.getSubscription().catch(() => null) : null;
  if (made) await made.unsubscribe().catch(() => false);
  await fetch("/call/push.unsubscribe", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: "{}",
    credentials: "same-origin",
  }).catch(() => null);
};

const subscribed = async () => {
  if (!("Notification" in window) || (await Notification.requestPermission()) !== "granted") return REFUSED;
  try {
    const manager = window.pushManager || (await navigator.serviceWorker.ready).pushManager;
    const made = (await manager.subscribe({ userVisibleOnly: true, applicationServerKey: form.dataset.push })).toJSON();
    const answer = await fetch("/call/push.subscribe", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ endpoint: made.endpoint, p256dh: made.keys.p256dh, auth: made.keys.auth }),
      credentials: "same-origin",
    });
    const kept = answer.ok ? await answer.json() : { error: {} };
    return kept.error ? kept.error.message || UNMADE : "";
  } catch {
    return UNMADE;
  }
};

if (form && said) {
  form.addEventListener("submit", async (event) => {
    if (form.dataset.subscribed) return;
    if (form.elements.on.value !== "on") {
      event.preventDefault();
      await unsubscribed();
      form.dataset.subscribed = "no";
      form.requestSubmit();
      return;
    }
    event.preventDefault();
    const problem = await subscribed();
    if (problem) {
      told(problem);
      return;
    }
    form.dataset.subscribed = "yes";
    form.requestSubmit();
  });
}
