// ==UserScript==
// @name         LosslessBob colour switch
// @namespace    losslessbob
// @version      1.0.1
// @description  Midnight / Black buttons on the LosslessBob site; goes with the "LosslessBob tape shelf" style
// @match        *://losslessbob.wonderingwhattochoose.com/*
// @match        *://www.losslessbob.wonderingwhattochoose.com/*
// @run-at       document-start
// @grant        none
// ==/UserScript==

// The colours are in the style; this only sets <html data-scheme> and remembers the choice.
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

  const add = () => {
    show();
    if (window !== top || document.contentType !== 'text/html' || !document.body) return;
    // blank cells hold a hard space; really empty ones can be left out on a phone
    for (const td of document.querySelectorAll('table[border="1"] td')) {
      if (!td.firstElementChild && !td.textContent.trim()) td.textContent = '';
    }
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
    document.body.prepend(box);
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
