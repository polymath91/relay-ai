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

    button = page.get_by_role(
        "button", name="Upload & tools", exact=True
    )

    button.click(timeout=10000)

    page.wait_for_timeout(1000)

    print("\n=== UPLOAD MENU OPTIONS ===")

    for item in page.locator(
        'button, [role="menuitem"], [role="option"]'
    ).all():
        if item.is_visible():
            print({
                "text": item.inner_text()[:100],
                "aria-label": item.get_attribute("aria-label")
            })

    print("\n=== FILE INPUTS ===")

    for item in page.locator('input[type="file"]').all():
        print({
            "accept": item.get_attribute("accept"),
            "multiple": item.get_attribute("multiple")
        })

