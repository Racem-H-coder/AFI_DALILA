// Turns the visible page into blocks to read aloud, in reading order:
// each text belongs to its nearest block (paragraph, heading, list item, card,
// button, link…), so nothing is read twice. Headings, links, buttons, fields and
// images are introduced ("Heading:", "Button:"…) so a blind user knows what
// they are. Hidden content and aria-hidden decorations are skipped; texts only
// meant for screen readers (sr-only) are kept.

const INTERACTIVE = 'a[href],button,[role="button"],[role="link"],[role="tab"],[role="switch"],[role="radio"],[role="option"],summary,label';
const FIELD = 'input:not([type="hidden"]),select,textarea';
const BLOCK_DISPLAY = /^(block|flex|grid|list-item|table|table-row|table-cell|table-caption|flow-root)$/;

function isHidden(el) {
  if (el.closest('[aria-hidden="true"],[hidden],.a11y-ui,[inert]')) return true;
  if (typeof el.checkVisibility === 'function') return !el.checkVisibility({ visibilityProperty: true, opacityProperty: false });
  const s = getComputedStyle(el);
  return s.display === 'none' || s.visibility === 'hidden' || !el.getClientRects().length;
}

function blockOf(el, root, cache) {
  let cur = el;
  while (cur && cur !== root) {
    if (cache.has(cur)) return cache.get(cur);
    if (cur.matches(INTERACTIVE) || /^H[1-6]$/.test(cur.tagName)) break;
    if (BLOCK_DISPLAY.test(getComputedStyle(cur).display)) break;
    cur = cur.parentElement;
  }
  const block = cur || root;
  cache.set(el, block);
  return block;
}

export function accessibleName(el) {
  const label = el.getAttribute('aria-label');
  if (label) return label;
  const by = el.getAttribute('aria-labelledby');
  if (by) {
    const txt = by.split(/\s+/).map((id) => document.getElementById(id)?.textContent || '').join(' ').trim();
    if (txt) return txt;
  }
  return (el.innerText || el.textContent || el.getAttribute('title') || '').trim();
}

export function fieldText(el, t) {
  const id = el.id && document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
  const wrap = el.closest('label');
  let wrapText = '';
  if (wrap) {
    const copy = wrap.cloneNode(true); // label text without the field's own options/value
    copy.querySelectorAll('select,input,textarea,[aria-hidden="true"]').forEach((x) => x.remove());
    wrapText = copy.textContent.trim();
  }
  const name = el.getAttribute('aria-label') || id?.textContent || wrapText || el.getAttribute('placeholder') || el.name || '';
  let value = '';
  if (el.tagName === 'SELECT') value = el.selectedOptions?.[0]?.textContent || '';
  else if (el.type === 'checkbox' || el.type === 'radio') value = el.checked ? t('on') : t('off');
  else value = el.value || '';
  return `${t('prefix.field')} : ${name.trim()}${value ? ` — ${value.trim()}` : ''}`;
}

function prefixFor(block, t) {
  if (/^H[1-6]$/.test(block.tagName) || block.getAttribute('role') === 'heading') return `${t('prefix.heading')} : `;
  if (block.matches('a[href],[role="link"]')) return `${t('prefix.link')} : `;
  if (block.matches('button,[role="button"],[role="tab"],[role="switch"],summary')) return `${t('prefix.button')} : `;
  return '';
}

/** Readable blocks of `root`: [{ text, el }]. `headingsOnly` keeps titles only. */
export function collectBlocks(root, t, { headingsOnly = false } = {}) {
  if (!root) return [];
  if (headingsOnly) {
    return [...root.querySelectorAll('h1,h2,h3,h4,[role="heading"]')]
      .filter((h) => !isHidden(h))
      .map((h) => ({ text: `${t('prefix.heading')} : ${accessibleName(h)}`, el: h }))
      .filter((b) => b.text.trim());
  }
  const cache = new Map();
  const groups = [];
  const byBlock = new Map();
  const doneInteractive = new Set();
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
    acceptNode(n) {
      if (n.nodeType === 1) {
        // Option lists are read through their field (selected value only); map
        // markers are numbers on a map, not text to read.
        if (/^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|SVG|CANVAS|OPTION|OPTGROUP|DATALIST)$/i.test(n.tagName)) return NodeFilter.FILTER_REJECT;
        if (n.getAttribute('aria-hidden') === 'true' || n.classList.contains('a11y-ui') || n.classList.contains('leaflet-container')) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      }
      if (n.parentElement?.closest('select,textarea')) return NodeFilter.FILTER_REJECT;
      return n.textContent.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP;
    },
  });
  const push = (el, text) => {
    const clean = text.replace(/\s+/g, ' ').trim();
    if (!clean) return;
    let g = byBlock.get(el);
    if (!g) {
      g = { el, parts: [] };
      byBlock.set(el, g);
      groups.push(g);
    }
    g.parts.push(clean);
  };
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (n.nodeType === 1) {
      const el = n;
      if (el.matches(FIELD)) {
        if (!isHidden(el)) push(el, fieldText(el, t));
        continue;
      }
      if (el.tagName === 'IMG' || el.getAttribute('role') === 'img') {
        const alt = el.getAttribute('alt') ?? el.getAttribute('aria-label');
        if (alt && alt.trim() && !isHidden(el)) push(el, `${t('prefix.image')} : ${alt}`);
        continue;
      }
      // Interactive elements named by aria-label (icon buttons): read their name once.
      if (el.matches(INTERACTIVE) && el.getAttribute('aria-label') && !doneInteractive.has(el) && !isHidden(el)) {
        doneInteractive.add(el);
        push(el, el.getAttribute('aria-label'));
      }
      continue;
    }
    const parent = n.parentElement;
    if (!parent || isHidden(parent)) continue;
    const block = blockOf(parent, root, cache);
    // A label is read with its field ("Field: Governorate — All"), not twice.
    const label = parent.closest('label');
    if (label && (label.querySelector(FIELD) || (label.htmlFor && document.getElementById(label.htmlFor)?.matches(FIELD)))) continue;
    const named = block.closest(INTERACTIVE);
    if (named && named.getAttribute('aria-label') && doneInteractive.has(named)) continue;
    push(block, n.textContent);
  }
  return groups.map((g) => ({ el: g.el, text: prefixFor(g.el, t) + g.parts.join(' ') }));
}

/** Text of a single element clicked or focused with "Read on click". */
export function textOfElement(el, t) {
  if (!el) return '';
  if (el.matches(FIELD)) return fieldText(el, t);
  if (el.tagName === 'IMG') return el.alt ? `${t('prefix.image')} : ${el.alt}` : '';
  const name = accessibleName(el);
  return name ? prefixFor(el, t) + name.replace(/\s+/g, ' ') : '';
}
