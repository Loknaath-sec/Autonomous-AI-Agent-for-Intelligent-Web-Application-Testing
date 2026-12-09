"""Browser executor and hybrid DOM/accessibility perception (Playwright, sync API)."""
from __future__ import annotations

import time
from typing import Any

from playwright.sync_api import Page, Error as PWError, TimeoutError as PWTimeout

ACTION_TIMEOUT_MS = 3000

# Runs inside the page. Returns interactive elements with role, accessible name,
# a unique CSS selector and structural context. data-gt is returned separately
# (ground truth for the evaluator only; never shown to an agent).
PERCEIVE_JS = r"""
() => {
  const visible = (el) => {
    const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
  };
  const roleOf = (el) => {
    const r = el.getAttribute('role'); if (r) return r;
    const t = el.tagName.toLowerCase();
    if (t === 'a' && el.hasAttribute('href')) return 'link';
    if (t === 'button') return 'button';
    if (t === 'textarea') return 'textbox';
    if (t === 'select') return 'combobox';
    if (t === 'input') {
      const ty = (el.getAttribute('type') || 'text').toLowerCase();
      if (['submit', 'button', 'reset'].includes(ty)) return 'button';
      if (ty === 'checkbox') return 'checkbox';
      if (ty === 'radio') return 'radio';
      return 'textbox';
    }
    return t;
  };
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const nameOf = (el) => {
    if (el.getAttribute('aria-label')) return clean(el.getAttribute('aria-label'));
    if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) return clean(l.innerText); }
    const lab = el.closest('label');
    if (lab) { const c = lab.cloneNode(true); c.querySelectorAll('input,textarea,select').forEach(n => n.remove()); const t = clean(c.innerText || c.textContent); if (t) return t; }
    if (el.getAttribute('placeholder')) return clean(el.getAttribute('placeholder'));
    return clean(el.innerText || el.value || el.getAttribute('title'));
  };
  const cssPath = (el) => {
    if (el.id) return '#' + CSS.escape(el.id);
    const parts = [];
    let cur = el;
    while (cur && cur.nodeType === 1 && cur.tagName.toLowerCase() !== 'body') {
      if (cur.id) { parts.unshift('#' + CSS.escape(cur.id)); break; }
      const tag = cur.tagName.toLowerCase();
      const sibs = Array.from(cur.parentNode.children).filter(c => c.tagName === cur.tagName);
      parts.unshift(sibs.length > 1 ? `${tag}:nth-of-type(${sibs.indexOf(cur) + 1})` : tag);
      cur = cur.parentElement;
    }
    if (!parts[0] || !parts[0].startsWith('#')) parts.unshift('body');
    const sel = parts.join(' > ');
    return document.querySelectorAll(sel).length === 1 ? sel : sel;
  };
  const ancestry = (el) => { const a = []; let c = el.parentElement; while (c && a.length < 6) { a.push(c.tagName.toLowerCase()); c = c.parentElement; } return a; };
  const nearText = (el) => { const card = el.closest('div'); return card ? clean(card.innerText).slice(0, 80) : ''; };
  const out = [];
  document.querySelectorAll('a[href],button,input,textarea,select,[role=button],[role=link]').forEach((el) => {
    if (!visible(el)) return;
    out.push({
      sel: cssPath(el), role: roleOf(el), name: nameOf(el).slice(0, 80),
      text: clean(el.innerText).slice(0, 60), href: el.getAttribute('href') || undefined,
      type: el.getAttribute('type') || undefined, value: (el.value !== undefined && el.tagName !== 'BUTTON') ? String(el.value).slice(0, 40) : undefined,
      tag: el.tagName.toLowerCase(), ancestry: ancestry(el), near: nearText(el),
      enabled: !el.disabled, gt: el.getAttribute('data-gt') || null,
    });
  });
  return {url: location.href, title: document.title, text: clean(document.body.innerText).slice(0, 1500), elements: out};
}
"""


class Browser:
    """One isolated browser context per task run (fresh cookies / localStorage)."""

    def __init__(self, browser, base_url: str):
        self.base_url = base_url.rstrip("/") + "/"
        self.context = browser.new_context(viewport={"width": 1440, "height": 1200})
        self.page: Page = self.context.new_page()
        self.dialogs: list[str] = []
        self.console_errors: list[str] = []
        self.net_failures: list[str] = []
        self.page.on("dialog", self._on_dialog)
        self.page.on("console", lambda m: self.console_errors.append(m.text) if m.type == "error" else None)
        self.page.on("pageerror", lambda e: self.console_errors.append(str(e)))
        self.page.on("requestfailed", lambda r: self.net_failures.append(f"{r.url} {r.failure}"))

    def _on_dialog(self, d):
        self.dialogs.append(d.message)
        try:
            d.dismiss()
        except PWError:
            pass

    def close(self):
        try:
            self.context.close()
        except PWError:
            pass

    def goto(self, path: str):
        url = path if path.startswith("http") else self.base_url + path.lstrip("/")
        if not url.startswith(self.base_url):
            raise ValueError("Navigation outside the benchmark site is not allowed.")
        self.page.goto(url, wait_until="domcontentloaded", timeout=10000)
        self._settle()

    def _settle(self):
        try:
            self.page.wait_for_load_state("domcontentloaded", timeout=5000)
        except PWTimeout:
            pass
        time.sleep(0.25)

    def perceive(self) -> dict[str, Any]:
        for _ in range(3):
            try:
                return self.page.evaluate(PERCEIVE_JS)
            except PWError:
                time.sleep(0.4)  # navigation in progress
        return {"url": self.page.url, "title": "", "text": "", "elements": []}

    def gt_of(self, sel: str) -> str | None:
        try:
            loc = self.page.locator(sel).first
            if loc.count() == 0:
                return None
            return loc.get_attribute("data-gt", timeout=1000)
        except PWError:
            return None

    def resolves(self, sel: str) -> bool:
        try:
            return self.page.locator(sel).count() > 0
        except PWError:
            return False

    def act(self, action: str, sel: str | None = None, value: str | None = None) -> dict[str, Any]:
        """Execute one primitive. Returns {'ok': bool, 'error': str|None}."""
        try:
            if action == "goto":
                self.goto(value or sel or "")
            elif action in ("click", "fill", "press", "hover"):
                if not sel:
                    return {"ok": False, "error": "SELECTOR_MISSING"}
                loc = self.page.locator(sel).first
                if loc.count() == 0:
                    return {"ok": False, "error": "SELECTOR_NOT_FOUND"}
                if action == "click":
                    loc.click(timeout=ACTION_TIMEOUT_MS)
                elif action == "fill":
                    loc.fill(value or "", timeout=ACTION_TIMEOUT_MS)
                elif action == "press":
                    loc.press(value or "Enter", timeout=ACTION_TIMEOUT_MS)
                else:
                    loc.hover(timeout=ACTION_TIMEOUT_MS)
                self._settle()
            elif action == "scroll":
                self.page.mouse.wheel(0, 600)
            else:
                return {"ok": False, "error": f"UNSUPPORTED_ACTION:{action}"}
            return {"ok": True, "error": None}
        except PWTimeout:
            return {"ok": False, "error": "TIMEOUT"}
        except (PWError, ValueError) as exc:
            msg = str(exc).splitlines()[0][:200]
            if "net::" in msg:
                return {"ok": False, "error": f"NETWORK:{msg}"}
            if "is not a valid selector" in msg or "Unexpected token" in msg or "SyntaxError" in msg:
                return {"ok": False, "error": "SELECTOR_NOT_FOUND"}
            return {"ok": False, "error": msg}

    def evidence(self) -> dict[str, Any]:
        s = self.perceive()
        return {"url": s["url"], "title": s["title"], "text": s["text"][:1200],
                "dialogs": self.dialogs[-5:], "console_errors": self.console_errors[-5:],
                "network_failures": self.net_failures[-5:]}

    def screenshot(self, path: str) -> bool:
        try:
            self.page.screenshot(path=path)
            return True
        except Exception:
            return False



def agent_view(state: dict[str, Any], limit: int = 40) -> dict[str, Any]:
    """What an LLM agent is shown: no data-gt, no internal fields."""
    els = []
    for e in state["elements"][:limit]:
        els.append({k: v for k, v in e.items() if k in ("sel", "role", "name", "text", "href", "type", "value") and v not in (None, "")})
    rel = state["url"].split("/")[-1]
    return {"url": rel, "title": state["title"], "visible_text": state["text"][:1200], "elements": els}
