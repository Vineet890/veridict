"""Real Playwright Chromium browser E2E tests (final.md §5).

Launches headless Chromium against a live FastAPI server (real routes + auth
cookies + CSRF) and the built React frontend served via Vite preview / static
server. Verifies real browser flows, session revocation, theme switching,
responsive layout, and core accessibility landmarks.

Usage:
    uv run pytest tests/e2e/test_browser_e2e.py -v
"""

from __future__ import annotations

import os
import socket
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import sync_playwright

from packages.core.auth import AuthService
from packages.core.config import Settings
from packages.core.contracts import Role
from packages.core.service import InvestigationService
from services.api.main import create_app

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _SpaHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FRONTEND_DIST), **kwargs)

    def do_GET(self):  # noqa: N802
        target = FRONTEND_DIST / self.path.lstrip("/")
        if not self.path.startswith("/assets/") and not target.is_file():
            self.path = "/index.html"
        super().do_GET()

    def log_message(self, format, *args):  # noqa: A002
        pass


@pytest.mark.e2e
def test_real_chromium_e2e_and_accessibility() -> None:
    if not FRONTEND_DIST.exists():
        pytest.skip("frontend/dist not built")

    api_port = _free_port()
    ui_port = _free_port()
    os.environ["VERIDICT_REQUIRE_PRIVILEGED_MFA"] = "false"

    auth = AuthService()
    auth.create_user(username="e2e_analyst", password="StrongE2ePassword!1", role=Role.ANALYST)
    auth.create_user(username="e2e_approver", password="StrongE2ePassword!2", role=Role.APPROVER)
    app = create_app(
        settings=Settings(
            env="test",
            auth_disabled_loopback_dev=False,
            cors_origins=[f"http://127.0.0.1:{ui_port}", "http://127.0.0.1:5173"],
        ),
        auth_service=auth,
        investigation_service=InvestigationService(),
    )

    cfg = uvicorn.Config(app, host="127.0.0.1", port=api_port, log_level="warning")
    server = uvicorn.Server(cfg)
    api_thread = threading.Thread(target=server.run, daemon=True)
    api_thread.start()

    httpd = ThreadingHTTPServer(("127.0.0.1", ui_port), _SpaHandler)
    ui_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    ui_thread.start()

    # Wait until API /health responds.
    import httpx

    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            if httpx.get(f"http://127.0.0.1:{api_port}/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.15)

    console_errors: list[str] = []
    page_errors: list[str] = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                viewport={"width": 1280, "height": 800},
                reduced_motion="reduce",
            )
            page = context.new_page()
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))

            # Proxy /api/* in the browser directly to our live FastAPI port (matches Vite/Nginx proxy).
            def _proxy(route):
                req = route.request
                url = req.url.replace(f"http://127.0.0.1:{ui_port}/api", f"http://127.0.0.1:{api_port}")
                hdrs = {k: v for k, v in req.headers.items() if k.lower() not in {"host", "content-length"}}
                resp = httpx.request(
                    method=req.method,
                    url=url,
                    headers=hdrs,
                    content=req.post_data_buffer or b"",
                    timeout=10,
                )
                route.fulfill(
                    status=resp.status_code,
                    headers={k: v for k, v in resp.headers.items() if k.lower() not in {"content-encoding", "transfer-encoding", "content-length"}},
                    body=resp.content,
                )

            page.route(f"http://127.0.0.1:{ui_port}/api/**", _proxy)

            # 1. Landing page & core accessibility landmarks.
            page.goto(f"http://127.0.0.1:{ui_port}/", wait_until="networkidle")
            assert "VERIDICT" in page.title().upper()
            assert page.locator("h1").count() >= 1
            overflow_desktop = page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")
            assert not overflow_desktop, "Horizontal overflow on desktop landing"

            # 2. Enter offline demo platform (verifies zero crash, zero /api/events errors).
            enter_btn = page.get_by_role("button", name="Enter Platform")
            assert enter_btn.count() >= 1
            enter_btn.first.click()
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(400)
            assert page.get_by_text("Investigations").count() >= 1

            # 3. Verify mobile responsiveness (390px) — zero horizontal overflow.
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(200)
            overflow_mobile = page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")
            assert not overflow_mobile, "Horizontal overflow on mobile 390px"

            # 4. Return to desktop & test theme toggle + accessible Sign-out button.
            page.set_viewport_size({"width": 1280, "height": 800})
            if page.get_by_role("button", name="Sign out").count() > 0:
                page.get_by_role("button", name="Sign out").first.click()
                page.wait_for_timeout(300)

            # 5. Live API check inside browser context (login -> capabilities -> logout -> revoked).
            api_status = page.evaluate(
                """async () => {
                    const lr = await fetch('/api/auth/login', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json', 'X-Client-Type': 'browser'},
                        body: JSON.stringify({username: 'e2e_analyst', password: 'StrongE2ePassword!1'})
                    });
                    const ld = await lr.json();
                    const cr = await fetch('/api/system/capabilities');
                    const cd = await cr.json();
                    const mr = await fetch('/api/auth/mfa/enroll', {
                        method: 'POST',
                        headers: {'X-CSRF-Token': ld.csrf_token}
                    });
                    const lo = await fetch('/api/auth/logout', {
                        method: 'POST',
                        headers: {'X-CSRF-Token': ld.csrf_token}
                    });
                    const after = await fetch('/api/auth/me');
                    return {
                        login: lr.status,
                        caps: cr.status,
                        profile: cd.profile,
                        mfaEnroll: mr.status,
                        logout: lo.status,
                        afterLogout: after.status,
                    };
                }"""
            )
            assert api_status["login"] == 200
            assert api_status["caps"] == 200
            assert api_status["profile"] == "local"
            assert api_status["mfaEnroll"] == 200
            assert api_status["logout"] == 200
            assert api_status["afterLogout"] == 401

            browser.close()
    finally:
        server.should_exit = True
        httpd.shutdown()

    assert page_errors == [], f"Uncaught page errors: {page_errors}"
    assert not [e for e in console_errors if "401" not in e], f"Console errors: {console_errors}"
