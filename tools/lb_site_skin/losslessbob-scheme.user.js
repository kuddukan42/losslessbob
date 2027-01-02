// ==UserScript==
// @name         LosslessBob colour switch
// @namespace    losslessbob
// @version      1.4.0
// @description  Midnight / Black buttons, page links and an LB number box at the top, cards on LB pages and year lists grouped by date for the LosslessBob site; goes with the "LosslessBob tape shelf" style
// @match        *://losslessbob.wonderingwhattochoose.com/*
// @match        *://www.losslessbob.wonderingwhattochoose.com/*
// @run-at       document-start
// @grant        none
// ==/UserScript==

// The looks are in the style; this sets <html data-scheme>, remembers it, and groups LB pages into cards.
(function () {
  const KEY = 'lb-scheme';
  const SCHEMES = ['midnight', 'black'];
  const root = () => document.documentElement;
  const saved = () => {
    try { return localStorage.getItem(KEY); } catch { return null; }
  };
  let current = SCHEMES.includes(saved()) ? saved() : SCHEMES[0];
  const buttons = [];

  const show = () => {
    root().dataset.scheme = current;
    for (const b of buttons) b.setAttribute('aria-pressed', b.value === current);
  };

  // the Year, Select Year and Home links at the bottom of a page go to the top, Home first
  const pageLinks = () => {
    const nav = document.createElement('nav');
    nav.id = 'lb-nav';
    for (const c of document.querySelectorAll('center')) {
      const a = c.firstElementChild;
      if (c.closest('table') || c.childElementCount !== 1 || a.nodeName !== 'A') continue;
      if (c.textContent.trim() !== a.textContent.trim()) continue;
      if (!/\/(LosslessBob|LBM-year|LBM-year-detail-\d+)\.html?$/i.test(a.pathname)) continue;
      nav.prepend(a);
      c.remove();
    }
    return nav;
  };

  // LB page: the site separates its blocks with lines; each block becomes a card, all files share one
  const cards = () => {
    const head = document.querySelector('table[border="1"]:has(th[width="60%"] + th[width="6%"])');
    if (!head) return;
    // the "registered users may add a comment" link no longer works
    for (const a of document.querySelectorAll('a[href*="subject=LB-COMMENT-"]')) a.remove();
    const blocks = [[]];
    for (let n = head.nextSibling; n;) {
      const next = n.nextSibling;
      if (n.nodeName === 'HR') { n.remove(); blocks.push([]); } else blocks.at(-1).push(n);
      n = next;
    }
    const make = (tag, name) => {
      const e = document.createElement(tag);
      if (name) e.className = name;
      return e;
    };
    const grid = make('div', 'lbc');
    const main = make('div', 'lbc-main');
    const foot = make('div', 'lbc-foot');
    let files;
    for (const block of blocks) {
      foot.append(...block.filter((n) => n.nodeName === 'CENTER'));   // centred lines at the end
      const rest = block.filter((n) => n.nodeName !== 'CENTER');
      const has = (sel) => rest.some((n) => n.nodeType === 1 && (n.matches(sel) || n.querySelector(sel)));
      if (!has('img, table') && !rest.some((n) => n.textContent.trim())) continue;
      const box = make(has('a[href*="/files/"]') ? 'div' : 'section');
      box.append(...rest);
      if (has('a[href*="/files/"]')) {
        if (!files) {
          files = make('section');
          files.append(Object.assign(make('h2'), { textContent: 'Files' }));
        }
        files.append(box);
      } else main.append(box);
    }
    grid.append(main);
    if (files) {
      const side = make('div', 'lbc-side');
      side.append(files);
      grid.append(side);
    }
    head.after(grid);
    if (foot.childElementCount) grid.after(foot);
  };

  // year lists: rows of one date belong together; the first row of each date gets a class
  const days = () => {
    if (!/\/LBM-year-detail-\d+\.html?$/i.test(location.pathname)) return;
    const table = document.querySelector('table[border="1"]:has(th[width="8%"] + th[width="47%"])');
    if (!table) return;
    table.classList.add('lb-days');
    let last;
    for (const row of table.rows) {
      const cell = row.cells[1];
      if (!cell || cell.nodeName !== 'TD') continue;
      const day = cell.textContent.trim();
      if (day !== last) row.className = last === undefined ? 'lb-day lb-day1' : 'lb-day';
      last = day;
    }
  };

  // "234", "00123" or "LB-234" opens that LB page
  const goBox = () => {
    const form = document.createElement('form');
    form.id = 'lb-go';
    const input = document.createElement('input');
    Object.assign(input, {
      type: 'text', inputMode: 'numeric', enterKeyHint: 'go', autocomplete: 'off', required: true,
      placeholder: 'LB number', title: 'An LB number, like 234 or 00123',
      pattern: '\\s*([Ll][Bb][\\s\\-]*)?0*[1-9][0-9]{0,4}\\s*',
    });
    input.setAttribute('aria-label', 'LB number');
    const button = Object.assign(document.createElement('button'), { textContent: 'Go' });
    form.append(input, button);
    form.addEventListener('submit', (e) => {
      e.preventDefault();
      const n = Number(input.value.replace(/\D/g, ''));
      location.assign(`/detail/LB-${String(n).padStart(5, '0')}.html`);
    });
    return form;
  };

  const add = () => {
    show();
    if (window !== top || document.contentType !== 'text/html' || !document.body) return;
    // blank cells hold a hard space; really empty ones can be left out on a phone
    for (const td of document.querySelectorAll('table[border="1"] td')) {
      if (!td.firstElementChild && !td.textContent.trim()) td.textContent = '';
    }
    const nav = pageLinks();
    cards();
    days();
    const bar = document.createElement('div');
    bar.id = 'lb-bar';
    if (nav.childElementCount) bar.append(nav);
    bar.append(goBox());
    const box = document.createElement('div');
    box.id = 'lb-scheme';
    for (const name of SCHEMES) {
      const b = document.createElement('button');
      b.type = 'button';
      b.value = name;
      b.textContent = name[0].toUpperCase() + name.slice(1);
      b.addEventListener('click', () => {
        current = name;
        try { localStorage.setItem(KEY, name); } catch { /* lasts for this page only */ }
        show();
      });
      buttons.push(b);
      box.append(b);
    }
    bar.append(box);
    document.body.prepend(bar);
    show();
  };

  // other open tabs follow
  window.addEventListener('storage', (e) => {
    if (e.key === KEY && SCHEMES.includes(e.newValue)) { current = e.newValue; show(); }
  });

  if (root()) show();   // before the page is drawn, so it doesn't flash in the other colour
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', add, { once: true });
  } else add();
})();
