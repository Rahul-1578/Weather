"""
Optional browser smoke test.  pip install playwright && playwright install chromium
Start the app first (python web_app.py), then:  python e2e_smoke.py [url]
"""
import sys

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5000"
with sync_playwright() as p:
    browser = p.chromium.launch()
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, geolocation={"latitude": 20.27, "longitude": 85.84}, permissions=["geolocation"])
    page, errors = ctx.new_page(), []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(URL)
    page.click("#welcomeCity")  # first-run welcome screen
    page.fill("#q", "Bhubaneswar")
    page.press("#q", "Enter")
    page.wait_for_function("document.querySelector('#temp').textContent.includes('°')", timeout=20000)
    page.screenshot(path="screenshot.png", full_page=True)
    browser.close()
assert not errors, errors
print("OK: weather loaded, no JavaScript errors. Screenshot saved to screenshot.png")
