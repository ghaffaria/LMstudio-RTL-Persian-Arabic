/* Local RTL/Vazirmatn adaptation, inspired by the supplied LM Studio RTL patch.
 * Does not replace text nodes, alter message data, or write application settings. */
(() => {
  'use strict';
  if (new URLSearchParams(location.search).has('component')) return;
  window.lmStudioRtlPatch?.disable();
  const output = '[data-message-index] .markdown-body';
  const input = '[aria-label="Chat input"]';
  const scopes = `${output}, ${input}`;
  const blocks = 'p,li,blockquote,h1,h2,h3,h4,h5,h6,table,ul,ol';
  const excluded = 'pre,code,.katex,.katex-display,math,mjx-container,.MathJax';
  const style = document.querySelector('link[data-lm-local-rtl]');
  const touched = new Set();
  let observer, timer, enabled = true;

  function direction(text) {
    let rtl = 0, ltr = 0;
    for (const letter of text) {
      if (!/\p{L}/u.test(letter)) continue;
      if (/[\p{Script=Arabic}\p{Script=Hebrew}]/u.test(letter)) rtl++;
      else ltr++;
    }
    return rtl ? (rtl >= ltr ? 'rtl' : 'ltr') : (ltr ? 'ltr' : 'auto');
  }
  function mark(el) {
    if (el.closest(excluded)) return;
    // Code/math must not decide the surrounding paragraph's language.
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let node, text = '';
    while ((node = walker.nextNode())) {
      if (!node.parentElement.closest(excluded)) text += node.nodeValue;
    }
    const value = 'value' in el ? el.value : text;
    const dir = direction(value || '');
    if (el.getAttribute('data-lm-local-dir') !== dir) el.setAttribute('data-lm-local-dir', dir);
    touched.add(el);
  }
  function pass() {
    timer = null;
    if (!enabled) return;
    for (const el of touched) if (!el.isConnected) touched.delete(el);
    document.querySelectorAll(scopes).forEach(root => {
      mark(root);
      root.querySelectorAll(blocks).forEach(mark);
    });
  }
  function schedule() {
    if (enabled && timer == null) timer = setTimeout(pass, 100);
  }
  function onInput(event) {
    const el = event.target.closest?.(input);
    if (el && !event.isComposing) { mark(el); schedule(); }
  }
  function disable() {
    enabled = false;
    observer?.disconnect();
    clearTimeout(timer);
    document.removeEventListener('input', onInput, true);
    document.removeEventListener('compositionend', onInput, true);
    touched.forEach(el => el.removeAttribute('data-lm-local-dir'));
    touched.clear();
    if (style) style.disabled = true;
  }
  function start() {
    if (!enabled) return;
    if (style) style.disabled = false;
    observer = new MutationObserver(changes => {
      if (changes.some(change => {
        const el = change.target.nodeType === 1 ? change.target : change.target.parentElement;
        return el?.closest(scopes) || [...change.addedNodes].some(n => n.nodeType === 1 && (n.matches(scopes) || n.querySelector(scopes)));
      })) schedule();
    });
    observer.observe(document.getElementById('root') || document.body, {subtree:true, childList:true, characterData:true});
    document.addEventListener('input', onInput, true);
    document.addEventListener('compositionend', onInput, true);
    pass();
  }
  window.lmStudioRtlPatch = {version:'1.0.0', disable};
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, {once:true});
  else start();
})();
