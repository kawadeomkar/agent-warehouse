// The phone rules of the hosting plan's 17.5 a page can be measured by, every folded section and every popover (More's
// sheet) opened first: nothing wider than the viewport, controls at least 44 px each way, text fields at 16 px, a name
// field nothing a phone's keyboard changes, one column: no two cards, sections, machines, grid cells or sign-ins side
// by side, and each control and link focused in turn, as the keyboard reaches it forwards and then backwards (which
// brings one in at the top edge), never whole under a bar fixed or stuck to the window's edge (WCAG 2.2's 2.4.11). Each rule broken, said. Each popover opened is closed again, of the
// kind it was, and the page scrolled back to its top.
(() => {
  for (const folded of document.querySelectorAll("details")) folded.open = true;
  // A manual popover opens beside another; an auto one would close the one before it.
  const opened = [];
  for (const sheet of document.querySelectorAll("[popover]")) {
    if (sheet.matches(":popover-open")) continue;
    opened.push([sheet, sheet.popover]);
    sheet.popover = "manual";
    sheet.showPopover();
  }
  const out = [];
  const seen = (el) => {
    const box = el.getBoundingClientRect();
    return box.width > 0 && box.height > 0 && getComputedStyle(el).visibility !== "hidden";
  };
  const named = (el) => {
    const id = el.id ? `#${el.id}` : "";
    const field = el.name ? `[${el.name}]` : "";
    return `${el.tagName.toLowerCase()}${id}${field} "${(el.textContent || el.value || "").trim().slice(0, 30)}"`;
  };
  // innerWidth grows with the content on a phone's viewport; the root's clientWidth is the viewport's own.
  const wide = document.documentElement.scrollWidth;
  const viewport = document.documentElement.clientWidth;
  if (wide > viewport) out.push(`the page is ${wide} px wide in ${viewport} px`);
  const controls = "button, select, textarea, summary, a.btn, nav a, input:not([type=hidden])";
  for (const el of document.querySelectorAll(controls)) {
    if (!seen(el)) continue;
    const ticked = el.type === "checkbox" || el.type === "radio";
    const box = (ticked && el.closest("label") ? el.closest("label") : el).getBoundingClientRect();
    const size = `${Math.round(box.width)}x${Math.round(box.height)}`;
    if (box.height < 43.5 || box.width < 43.5) out.push(`${named(el)} is ${size}`);
  }
  const typed = "input:not([type=hidden]):not([type=checkbox]):not([type=radio]), textarea, select";
  for (const el of document.querySelectorAll(typed)) {
    const size = parseFloat(getComputedStyle(el).fontSize);
    if (seen(el) && size < 16) out.push(`${named(el)} has text of ${size} px`);
  }
  const names = [
    "input[name=name], input[name=names], textarea[name=names], input[name=confirm], input[name=host]",
    "input[name=machines], input#typed",
  ].join(", ");
  for (const el of document.querySelectorAll(names)) {
    if (el.type === "hidden") continue;
    const said = (attribute) => el.getAttribute(attribute) === "off";
    const kept = said("autocapitalize") && said("autocorrect") && !el.spellcheck;
    if (!kept) out.push(`${named(el)} lets the keyboard change a name`);
  }
  const kinds = "main .card, main section, main article, main aside, main .mc, .grid3 > *, .signins > li";
  const blocks = [...document.querySelectorAll(kinds)].filter(seen);
  for (const [at, one] of blocks.entries()) {
    for (const other of blocks.slice(at + 1)) {
      if (one.contains(other) || other.contains(one)) continue;
      const a = one.getBoundingClientRect(), b = other.getBoundingClientRect();
      const level = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1;
      const beside = a.right <= b.left + 1 || b.right <= a.left + 1;
      if (level && beside) out.push(`${named(one)} and ${named(other)} side by side`);
    }
  }
  for (const [sheet, kind] of opened) {
    sheet.hidePopover();
    sheet.popover = kind;
  }
  const edge = (el) => ["fixed", "sticky"].includes(getComputedStyle(el).position);
  const bars = [...document.querySelectorAll("body *")].filter((el) => edge(el) && seen(el));
  const under = (bar, box) => {
    const hit = (x, y) => bar.contains(document.elementFromPoint(x, y));
    const left = Math.max(box.left + 1, 0), right = Math.min(box.right - 1, viewport - 1);
    return hit((left + right) / 2, (box.top + box.bottom) / 2) && hit(left, box.top + 1) && hit(right, box.bottom - 1);
  };
  const focusable = [...document.querySelectorAll(`${controls}, a[href]`)];
  for (const el of [...focusable, ...[...focusable].reverse()]) {
    if (!seen(el) || bars.some((bar) => bar.contains(el))) continue;
    el.focus();
    if (document.activeElement !== el) continue;
    const box = el.getBoundingClientRect();
    for (const bar of bars.filter((one) => under(one, box))) {
      out.push(`${named(el)} is focused whole under ${named(bar)}`);
    }
  }
  document.activeElement?.blur?.();
  window.scrollTo(0, 0);
  return out;
})();
