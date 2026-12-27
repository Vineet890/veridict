"""Capture dark/light provenance UI frames into assets/reference/out/ (gitignored)."""

from __future__ import annotations

import http.client
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[1]
FRONTEND = REPO_ROOT / "frontend"
OUT = REPO_ROOT / "assets" / "reference" / "out"
PORT = 4179
URL = f"http://127.0.0.1:{PORT}"


def _wait_ready(port: int, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        conn: http.client.HTTPConnection | None = None
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
            conn.request("GET", "/")
            if conn.getresponse().status == 200:
                return
        except (OSError, http.client.HTTPException):
            time.sleep(0.3)
        finally:
            if conn is not None:
                conn.close()
    raise RuntimeError(f"vite preview did not start on port {port}")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["VITE_DEMO_MODE"] = "true"
    npx_bin = shutil.which("npx") or "npx"
    proc = subprocess.Popen(
        [npx_bin, "vite", "preview", "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=str(FRONTEND),
        env=env,
        shell=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        _wait_ready(PORT)
        with sync_playwright() as p:
            browser = None
            for channel in ("msedge", "chrome"):
                try:
                    browser = p.chromium.launch(channel=channel)
                    break
                except Exception:  # noqa: BLE001 -- try next system browser channel
                    continue
            if browser is None:
                sys.exit("No system Edge/Chrome browser channel available.")

            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(URL, wait_until="networkidle")
            page.get_by_role("button", name="Enter Platform").first.click()
            page.wait_for_selector("table tbody tr", timeout=15000)

            page.evaluate("document.documentElement.classList.add('dark')")
            page.get_by_role("button", name="New investigation").click()
            page.wait_for_selector("#portfolio-name", timeout=10000)
            page.wait_for_timeout(250)
            page.screenshot(path=str(OUT / "provenance_portfolio_dark.png"))

            page.get_by_role("button", name="Cancel").click()
            page.wait_for_timeout(200)
            page.locator("table tbody tr").first.click()
            page.wait_for_timeout(500)
            page.screenshot(path=str(OUT / "provenance_detail_dark.png"))

            page.evaluate("document.documentElement.classList.remove('dark')")
            page.wait_for_timeout(350)
            page.screenshot(path=str(OUT / "provenance_detail_light.png"))
            browser.close()
        print("Saved provenance screenshots to", OUT)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    main()
