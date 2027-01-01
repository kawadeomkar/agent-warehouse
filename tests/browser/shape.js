// The shell's shape at the viewport's width, every folded section opened first: nothing wider than the viewport, every
// control at least 24 px each way (WCAG 2.2's 2.5.8), and the shell its width asks for: the tabs below 768 px, from 768
// the rail of icons, 64 px wide, each link named with its label hidden, from 1024 the sidebar with its labels, 232 px
// wide, never two at once, the screen never under the rail or the sidebar, and from 1280 the screen held to 1200 px;
// and each sign-in's chip of the fleet whole in its cell.
// Each rule broken, said.
(() => {
  for (const folded of document.querySelectorAll("details")) folded.open = true;
  const out = [];
  const seen = (el) => {
    if (!el) return false;
    const box = el.getBoundingClientRect();
    return box.width > 0 && box.height > 0 && getComputedStyle(el).visibility !== "hidden";
  };
  const named = (el) => {
    const id = el.id ? `#${el.id}` : "";
    const field = el.name ? `[${el.name}]` : "";
    return `${el.tagName.toLowerCase()}${id}${field} "${(el.textContent || el.value || "").trim().slice(0, 30)}"`;
  };
  // The media queries read the viewport's width with its scrollbar, innerWidth; the page's own width leaves it out.
  const width = window.innerWidth;
  const wide = document.documentElement.scrollWidth;
  const viewport = document.documentElement.clientWidth;
  if (wide > viewport) out.push(`the page is ${wide} px wide in ${viewport} px`);
  const controls = "button, select, textarea, summary, a.btn, a.chip, nav a, input:not([type=hidden])";
  for (const el of document.querySelectorAll(controls)) {
    if (!seen(el)) continue;
    const ticked = el.type === "checkbox" || el.type === "radio";
    const box = (ticked && el.closest("label") ? el.closest("label") : el).getBoundingClientRect();
    const size = `${Math.round(box.width)}x${Math.round(box.height)}`;
    if (box.height < 23.5 || box.width < 23.5) out.push(`${named(el)} is ${size}`);
  }
  // A sign-in's chip in the fleet's table: whole in its cell, its words' letters on one line each.
  for (const chip of document.querySelectorAll(".marks .prov")) {
    if (!seen(chip)) continue;
    const cell = chip.closest("td").getBoundingClientRect();
    const box = chip.getBoundingClientRect();
    if (box.right > cell.right + 0.5 || box.bottom > cell.bottom + 0.5) out.push(`${named(chip)} is past its cell`);
    const nodes = document.createTreeWalker(chip, NodeFilter.SHOW_TEXT);
    for (let node = nodes.nextNode(); node; node = nodes.nextNode()) {
      if (node.parentElement.closest(".vh")) continue;
      for (const word of node.data.matchAll(/\S+/g)) {
        const range = document.createRange();
        range.setStart(node, word.index);
        range.setEnd(node, word.index + word[0].length);
        const lines = new Set([...range.getClientRects()].map((line) => Math.round(line.top)));
        const last = range.getBoundingClientRect();
        if (lines.size > 1) out.push(`${named(chip)} breaks "${word[0]}"`);
        if (last.right > box.right + 0.5 || last.bottom > box.bottom + 0.5) out.push(`${named(chip)} cuts "${word[0]}"`);
      }
    }
  }
  const main = document.querySelector("main");
  const screen = main ? main.getBoundingClientRect() : null;
  if (width >= 1280 && screen && screen.width > 1200.5) out.push(`main is ${Math.round(screen.width)} px wide`);
  const side = document.querySelector('nav[aria-label="Main"]');
  const tabs = document.querySelector('nav[aria-label="Tabs"]');
  if (!side && !tabs) return out;
  const asked = width < 768 ? "tabs" : width < 1024 ? "rail" : "sidebar";
  const links = side ? [...side.querySelectorAll("a")] : [];
  const shown = (label) => label.getBoundingClientRect().width > 1;
  const labelled = links.filter((link) => [...link.querySelectorAll(".label")].some(shown));
  let drawn = "nothing";
  if (seen(side) && seen(tabs)) drawn = "the side and the tabs";
  else if (seen(tabs)) drawn = "tabs";
  else if (seen(side) && labelled.length === 0) drawn = "rail";
  else if (seen(side) && labelled.length === links.length) drawn = "sidebar";
  else if (seen(side)) drawn = `a side with ${labelled.length} of ${links.length} labels`;
  if (drawn !== asked) out.push(`the shell is ${drawn} at ${width} px, not the ${asked}`);
  const across = { rail: 64, sidebar: 232 }[drawn];
  const drawnAcross = Math.round(side.getBoundingClientRect().width);
  if (across && drawnAcross !== across) out.push(`the ${drawn} is ${drawnAcross} px wide, not ${across}`);
  for (const link of links) if (seen(link) && !link.textContent.trim()) out.push(`${named(link)} has no name`);
  const edge = seen(side) ? side.getBoundingClientRect().right : 0;
  if (screen && screen.left < edge - 0.5) out.push(`main starts at ${Math.round(screen.left)} px, under the side`);
  return out;
})();
