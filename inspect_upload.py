from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.connect_over_cdp(
        "http://127.0.0.1:9222",
        no_defaults=True
    )

    pages = [
        page for ctx in browser.contexts
        for page in ctx.pages
        if page.url.startswith("https://gemini.google.com/")
    ]

    if len(pages) != 1:
        raise SystemExit("Open exactly one Gemini tab.")

    page = pages[0]

    print("\n=== VISIBLE BUTTONS ===")

    for button in page.locator("button").all():
        if button.is_visible():
            print({
                "text": button.inner_text()[:80],
                "aria-label": button.get_attribute("aria-label"),
                "title": button.get_attribute("title"),
                "data-testid": button.get_attribute("data-testid")
            })

    print("\n=== FILE INPUTS ===")

    for item in page.locator('input[type="file"]').all():
        print({
            "accept": item.get_attribute("accept"),
            "multiple": item.get_attribute("multiple")
        })

