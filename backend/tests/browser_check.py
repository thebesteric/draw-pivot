import hashlib
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright
from test_connector import OWNER, RESULT, SOURCE, local_server  # noqa: F401


def test_panel(server):
    """Verify the dashboard with an ephemeral local server and a simulated device."""
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1200, "height": 780})
        page.set_default_timeout(11000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(server)
        page.fill("#key", "invalid")
        page.click("#auth button")
        page.get_by_role("alert").wait_for()
        page.fill("#key", OWNER)
        page.click("#auth button")
        page.click("#pair")
        page.locator("#code").wait_for()
        code = page.locator("#code").inner_text()
        data = (
            httpx.post(
                server + "/api/pair",
                json={"code": code, "name": "CAD 测试设备"},
                trust_env=False,
            )
            .raise_for_status()
            .json()
        )
        page.wait_for_function("document.querySelector('#target').value.length>0")
        page.locator("#code").wait_for(state="hidden")
        page.get_by_text("设备已配对", exact=True).wait_for()
        page.set_input_files(
            "#source",
            {
                "name": "blank.dwg",
                "mimeType": "application/octet-stream",
                "buffer": SOURCE,
            },
        )
        page.set_input_files(
            "#plan", str(Path(__file__).resolve().parents[2] / "examples/room.json")
        )
        with page.expect_response("**/api/jobs") as resp:
            page.click("#submit")
        job = resp.value.json()["id"]
        r = httpx.post(
            server + "/api/jobs/" + job + "/result",
            headers={"Authorization": "Bearer " + data["token"]},
            data={"sha256": hashlib.sha256(RESULT).hexdigest()},
            files={"result": ("test.dwg", RESULT)},
            trust_env=False,
        )
        r.raise_for_status()
        page.get_by_text("下载 DWG").wait_for()
        with page.expect_download() as download:
            page.get_by_text("下载 DWG").click()
        assert Path(download.value.path()).read_bytes() == RESULT
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.on("dialog", lambda dialog: dialog.accept())
        page.get_by_role("button", name="解绑", exact=True).click()
        page.wait_for_function("document.querySelector('#target').disabled")
        page.click("#logout")
        assert page.locator("#key").input_value() == ""
        assert not errors, errors
        browser.close()
