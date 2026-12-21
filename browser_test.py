import asyncio
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto("https://www.instagram.com/")
        print("BROWSER_TEST_SUCCESS")
        print("Title:", await page.title())
        await browser.close()

asyncio.run(main())
