"""Build the three benchmark site variants used by the experiment.

    sites/clean    - reference DemoStore, no known defects
    sites/faulty   - clean + five seeded functional faults (F1-F5)
    sites/mutated  - clean + five locator-mutation families (M1-M5), behaviour unchanged

Every interactive element that a task touches carries a hidden data-gt="..."
attribute. Agents never see it (perception does not report data-* attributes);
the evaluator uses it to check whether a healed selector hit the right element.

Run:  python make_sites.py
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITES = ROOT / "sites"

STYLE = """
body { font-family: Arial, sans-serif; margin: 0; background: #f8fafc; color: #0f172a; }
nav { display: flex; justify-content: space-between; padding: 20px 40px; background: #0f172a; color: white; }
nav a { color: white; margin: 0 10px; text-decoration: none; }
.container { max-width: 1000px; margin: 30px auto; padding: 24px; background: white; border-radius: 12px; }
.button { display: inline-block; background: #06b6d4; color: black; padding: 10px 18px; border-radius: 8px; border: none; text-decoration: none; cursor: pointer; }
.button.secondary { background: #e2e8f0; }
.grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 20px; }
.product { border: 1px solid #e2e8f0; padding: 20px; border-radius: 10px; }
.status { min-height: 20px; color: #b91c1c; }
.ok { color: #166534; }
form { display: grid; gap: 12px; max-width: 420px; }
input, textarea { padding: 10px; border: 1px solid #cbd5e1; border-radius: 8px; }
"""

NAV = """<nav>
  <div><strong>DemoStore</strong></div>
  <div>
    <a href="index.html" data-gt="nav-home">Home</a>
    <a href="login.html" data-gt="nav-login">Login</a>
    <a href="products.html" data-gt="nav-products">Products</a>
    <a href="cart.html" data-gt="nav-cart">Cart</a>
    <a href="contact.html" data-gt="nav-contact">Contact</a>
  </div>
</nav>"""


def page(title: str, body: str, script: str = "") -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{title}</title>
<style>{STYLE}</style>
</head>
<body>
{NAV}
<div class="container">
{body}
</div>
<script>
{script}
</script>
</body>
</html>
"""


CLEAN = {
    "index.html": page("DemoStore - Home", """
<h1>Shop smarter, faster, and with confidence.</h1>
<p>Welcome to DemoStore. Browse our products or contact us.</p>
<a class="button" href="products.html" data-gt="home-browse">Browse products</a>
<h2>Popular products</h2>
<div class="grid">
  <div class="product"><h3>Laptop Pro</h3><p>$1299</p><a class="button" href="product-details.html?id=laptop-pro" data-gt="home-details-laptop">View details</a></div>
  <div class="product"><h3>Wireless Mouse</h3><p>$49</p></div>
  <div class="product"><h3>Mechanical Keyboard</h3><p>$89</p></div>
</div>"""),

    "login.html": page("Login", """
<h1>Login</h1>
<form id="login-form">
  <label><div>Email</div><input id="email" type="email" placeholder="user@example.com" data-gt="login-email" /></label>
  <label><div>Password</div><input id="password" type="password" placeholder="Password" data-gt="login-password" /></label>
  <button id="login-btn" class="button" type="submit" data-gt="login-submit">Login</button>
  <div id="message" class="status" role="alert"></div>
</form>""", """
const form = document.getElementById('login-form');
const message = document.getElementById('message');
form.addEventListener('submit', (event) => {
  event.preventDefault();
  const email = document.getElementById('email').value.trim();
  const password = document.getElementById('password').value;
  if (!email || !password) {
    message.textContent = 'Please enter both email and password.'; /*F5*/
    return;
  }
  if (email === 'user@example.com' && password === 'secret123') {
    window.location.href = 'products.html?login=ok';
    return;
  }
  message.textContent = 'Invalid email or password. Please try again.'; /*F4*/
});"""),

    "products.html": page("Products", """
<h1>Products</h1>
<p id="welcome"></p>
<div>
  <input type="text" id="search-input" aria-label="Search products" placeholder="Search products" data-gt="search-box" />
  <button class="button" id="search-btn" data-gt="search-submit">Search</button>
</div>
<p id="search-status"></p>
<div class="grid" id="product-grid">
  <div class="product"><h3>Laptop Pro</h3><p>$1299</p><a class="button" href="product-details.html?id=laptop-pro" data-gt="details-laptop">View details</a></div>
  <div class="product"><h3>Gaming Laptop</h3><p>$1699</p><a class="button" href="product-details.html?id=gaming-laptop" data-gt="details-gaming">View details</a></div>
  <div class="product"><h3>USB-C Hub</h3><p>$59</p><a class="button" href="product-details.html?id=hub" data-gt="details-hub">View details</a></div>
</div>""", """
if (new URLSearchParams(location.search).get('login') === 'ok') {
  document.getElementById('welcome').textContent = 'Welcome back! You are logged in.';
}
document.getElementById('search-btn').addEventListener('click', () => {
  const q = document.getElementById('search-input').value.trim().toLowerCase();
  let shown = 0;
  document.querySelectorAll('#product-grid .product').forEach((card) => {
    const match = card.querySelector('h3').textContent.toLowerCase().includes(q);
    card.style.display = match ? '' : 'none';
    if (match) shown += 1;
  });
  document.getElementById('search-status').textContent = shown ? `${shown} result(s) for "${q}"` : 'No items found';
});"""),

    "product-details.html": page("Product details - Laptop Pro", """
<p>Product / Laptop Pro</p>
<h1>Laptop Pro</h1>
<p>Powerful laptop for research, coding, and productivity.</p>
<p><strong>$1299</strong></p>
<button id="add-to-cart" class="button" data-gt="add-cart">Add to cart</button>
<a class="button secondary" href="cart.html" data-gt="details-go-cart">Go to cart</a>
<p id="cart-count">Cart count: 0</p>""", """
const show = () => { document.getElementById('cart-count').textContent = `Cart count: ${localStorage.getItem('cart-count') || '0'}`; };
show();
document.getElementById('add-to-cart').addEventListener('click', () => {
  const next = Number(localStorage.getItem('cart-count') || '0') + 1;
  localStorage.setItem('cart-count', String(next));
  show();
});"""),

    "cart.html": page("Cart", """
<h1>Cart</h1>
<div id="cart-lines"></div>
<p id="total"></p>
<button class="button" id="checkout" data-gt="checkout">Checkout</button>""", """
const qty = Number(localStorage.getItem('cart-count') || '0');
const lines = document.getElementById('cart-lines');
if (qty === 0) {
  lines.textContent = 'Your cart is empty.';
  document.getElementById('total').textContent = 'Total: $0';
} else {
  lines.textContent = `Laptop Pro x ${qty} ($1299 each)`;
  document.getElementById('total').textContent = `Total: $${1299 * qty}`; /*F2*/
}
document.getElementById('checkout').addEventListener('click', () => { window.location.href = 'checkout.html'; });"""),

    "checkout.html": page("Checkout", """
<h1>Checkout</h1>
<p>Order summary. Payment is disabled in this demo store.</p>"""),

    "contact.html": page("Contact", """
<h1>Contact us</h1>
<form id="contact-form">
  <label><div>Name</div><input id="c-name" type="text" placeholder="Your name" data-gt="contact-name" /></label>
  <label><div>Email</div><input id="c-email" type="email" placeholder="your@email.com" data-gt="contact-email" /></label>
  <label><div>Message</div><textarea id="c-msg" rows="4" placeholder="How can we help?" data-gt="contact-msg"></textarea></label>
  <button id="c-send" class="button" type="submit" data-gt="contact-send">Send</button>
  <div id="c-status" class="status" role="status"></div>
</form>""", """
document.getElementById('contact-form').addEventListener('submit', (event) => {
  event.preventDefault();
  const status = document.getElementById('c-status');
  const name = document.getElementById('c-name').value.trim();
  const email = document.getElementById('c-email').value.trim();
  const msg = document.getElementById('c-msg').value.trim();
  if (!name || !email || !msg) { /*F1*/
    status.className = 'status';
    status.textContent = 'Please fill in all fields.';
    return;
  }
  status.className = 'status ok';
  status.textContent = 'Thank you! Your message has been sent.';
});"""),
}


# ---------------------------------------------------------------- faults
def make_faulty(pages: dict[str, str]) -> dict[str, str]:
    p = dict(pages)
    # F1: contact form accepts empty required input
    p["contact.html"] = p["contact.html"].replace("if (!name || !email || !msg) { /*F1*/", "if (false) { /*F1*/")
    # F2: cart total ignores quantity
    p["cart.html"] = p["cart.html"].replace("`Total: $${1299 * qty}`; /*F2*/", "`Total: $${1299}`; /*F2*/")
    # F3: Products link in the home-page navigation leads to the wrong route
    p["index.html"] = p["index.html"].replace('<a href="products.html" data-gt="nav-products">', '<a href="cart.html" data-gt="nav-products">')
    # F4: login succeeds with invalid credentials
    p["login.html"] = p["login.html"].replace(
        "message.textContent = 'Invalid email or password. Please try again.'; /*F4*/",
        "window.location.href = 'products.html?login=ok'; /*F4*/")
    # F5: empty-field validation message never renders
    p["login.html"] = p["login.html"].replace(
        "message.textContent = 'Please enter both email and password.'; /*F5*/", "/*F5*/")
    for a, b in [("F1", "contact.html"), ("F2", "cart.html"), ("F3", "index.html")]:
        assert p[b] != pages[b], a
    assert "Please enter both" not in p["login.html"] and "Invalid email" not in p["login.html"]
    return p


# ---------------------------------------------------------------- mutations
ID_MAP = {  # M4 identifier renaming
    "email": "user-mail", "password": "user-secret", "login-btn": "signin-action", "message": "login-feedback",
    "login-form": "auth-form", "search-input": "q", "search-btn": "run-search", "add-to-cart": "basket-add",
    "cart-count": "basket-count", "checkout": "proceed", "c-name": "contact-fullname", "c-email": "contact-mail",
    "c-msg": "contact-body", "c-send": "contact-submit", "c-status": "contact-feedback", "total": "grand-total",
    "cart-lines": "basket-lines", "search-status": "result-info", "product-grid": "catalogue", "welcome": "greeting",
    "contact-form": "enquiry-form",
}


def mutate(html: str) -> str:
    # M1 class renaming
    html = html.replace('class="button secondary"', 'class="cta-x2 alt-x2"').replace('class="button"', 'class="cta-x2"')
    html = html.replace(".button.secondary", ".cta-x2.alt-x2").replace(".button", ".cta-x2")
    html = html.replace('class="product"', 'class="tile-x2"').replace(".product", ".tile-x2")
    # M4 identifier renaming (attributes, selectors and script references)
    for old, new in ID_MAP.items():
        html = html.replace(f'id="{old}"', f'id="{new}"')
        html = html.replace(f"getElementById('{old}')", f"getElementById('{new}')")
        html = html.replace(f"'#{old} ", f"'#{new} ")
    # M2 wrapper insertion around buttons and form fields
    html = re.sub(r"(<button[^>]*>.*?</button>)", r'<span class="wrap-x2"><span>\1</span></span>', html)
    html = re.sub(r"(<input[^>]*/>)", r'<div class="field-x2">\1</div>', html)
    # M3 sibling reordering: navigation links reversed, product cards reversed
    nav = re.search(r"(<nav>.*?<div>\s*<strong>DemoStore</strong></div>\s*<div>)(.*?)(</div>\s*</nav>)", html, re.S)
    links = re.findall(r"<a [^>]*>.*?</a>", nav.group(2))
    html = html[:nav.start(2)] + "\n    " + "\n    ".join(reversed(links)) + "\n  " + html[nav.end(2):]
    grid = re.search(r'(<div class="grid"[^>]*>)(.*?)(\n</div>)', html, re.S)
    if grid:
        cards = re.findall(r'<div class="tile-x2">.*?</div>(?=\s*(?:<div class="tile-x2">|$))', grid.group(2), re.S)
        if len(cards) > 1:
            html = html[:grid.start(2)] + "\n  " + "\n  ".join(reversed(cards)) + html[grid.end(2):]
    # M5 attribute reshuffling: placeholders reworded, type moved after data attributes
    html = html.replace('placeholder="user@example.com"', 'placeholder="name@domain.com"')
    html = html.replace('placeholder="your@email.com"', 'placeholder="you@company.org"')
    html = html.replace('placeholder="Your name"', 'placeholder="Full name"')
    html = re.sub(r'<input ([^>]*?)type="(\w+)" ([^>]*?)/>', r'<input \1\3 type="\2" />', html)
    return html


def write(name: str, pages: dict[str, str]):
    d = SITES / name
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    for fn, html in pages.items():
        (d / fn).write_text(html, encoding="utf-8")


if __name__ == "__main__":
    write("clean", CLEAN)
    write("faulty", make_faulty(CLEAN))
    write("mutated", {k: mutate(v) for k, v in CLEAN.items()})
    print("Sites written to", SITES)
