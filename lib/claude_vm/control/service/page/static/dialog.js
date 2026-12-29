// The page's dialogs: a click on an element marked data-dialog="<id>" opens <dialog id="<id>"> by showModal() in
// place of what the element does, the focus put inside it (its autofocus control, else its first), and gives the
// focus back to that element once the dialog closes, by its form method="dialog", by Escape or otherwise. With no
// script, the element does what it is: a link goes, a submit button submits its form. No markup is written and no
// style set. A link clicked with a modifier key opens where the browser opens it, as with no script.
const opened = (event) => {
  if (event.defaultPrevented || event.button !== 0) return;
  const opener = event.target instanceof Element ? event.target.closest("[data-dialog]") : null;
  if (!(opener instanceof HTMLElement)) return;
  const elsewhere = event.metaKey || event.ctrlKey || event.shiftKey || event.altKey;
  if (elsewhere && opener instanceof HTMLAnchorElement) return;
  const dialog = document.getElementById(opener.dataset.dialog);
  if (!(dialog instanceof HTMLDialogElement) || dialog.open) return;
  event.preventDefault();
  dialog.addEventListener(
    "close",
    () => {
      if (opener.isConnected) opener.focus();
    },
    { once: true },
  );
  dialog.showModal();
};

document.addEventListener("click", opened);
