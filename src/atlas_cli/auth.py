"""Extract Atlas session cookies from the user's local browser and build an httpx client."""

from __future__ import annotations

import http.cookiejar
from typing import Literal

import browser_cookie3
import httpx

from atlas_cli.errors import AuthError

ATLAS_DOMAIN = "atlas.ai.umich.edu"
ATLAS_BASE_URL = f"https://{ATLAS_DOMAIN}"

# Django session cookie (observed: `sessionid`). djangosaml2 leaves the default name.
SESSION_COOKIE_CANDIDATES = ("sessionid", "saml_session")

Browser = Literal["chrome", "brave", "arc", "edge", "firefox"]


def load_cookies(browser: Browser = "chrome") -> http.cookiejar.CookieJar:
    """Load cookies for atlas.ai.umich.edu from the named browser.

    Raises AuthError if the browser isn't supported or no session cookie is found.
    """
    loaders = {
        "chrome": browser_cookie3.chrome,
        "brave": browser_cookie3.brave,
        "arc": browser_cookie3.arc,
        "edge": browser_cookie3.edge,
        "firefox": browser_cookie3.firefox,
    }
    if browser not in loaders:
        raise AuthError(f"unsupported browser: {browser}")
    try:
        jar = loaders[browser](domain_name=ATLAS_DOMAIN)
    except Exception as e:
        raise AuthError(
            f"failed to read cookies from {browser}: {e}. "
            "On first run macOS will prompt for Keychain access — click Always Allow."
        ) from e

    names = {c.name for c in jar if ATLAS_DOMAIN in (c.domain or "")}
    if not any(n in names for n in SESSION_COOKIE_CANDIDATES):
        raise AuthError(
            f"no session cookie found for {ATLAS_DOMAIN} in {browser}. "
            f"Expected one of {SESSION_COOKIE_CANDIDATES}. "
            f"Log in to https://{ATLAS_DOMAIN}/ in {browser.capitalize()} and try again."
        )
    return jar


def build_client(browser: Browser = "chrome", timeout: float = 60.0) -> httpx.Client:
    """Build an httpx client pre-loaded with Atlas cookies.

    - follow_redirects is False so we can detect session expiry (302 -> /accounts/login/).
    - Timeout defaults to 60s because some Atlas endpoints (instructor/course-data) are slow.
    """
    jar = load_cookies(browser)
    csrf = next((c.value for c in jar if c.name == "csrftoken"), None)
    headers = {
        "User-Agent": "atlas-cli/0.1 (+personal use)",
        "Accept": "application/json, text/html;q=0.9, */*;q=0.1",
        "Referer": f"{ATLAS_BASE_URL}/",
    }
    if csrf:
        headers["X-CSRFToken"] = csrf
    return httpx.Client(
        base_url=ATLAS_BASE_URL,
        cookies=jar,
        headers=headers,
        timeout=timeout,
        follow_redirects=False,
    )


def verify_session(client: httpx.Client) -> dict[str, str]:
    """Hit an auth-gated endpoint to confirm the session is live."""
    r = client.get("/api/completed-courses.json")
    if r.status_code == 302 and "/accounts/login/" in r.headers.get("location", ""):
        raise AuthError(
            "session expired — log in to https://atlas.ai.umich.edu/ in your browser and re-run."
        )
    if r.status_code == 403:
        raise AuthError("403 from Atlas — cookies present but session not valid.")
    r.raise_for_status()
    return {"status": "ok", "endpoint": "/api/completed-courses.json"}
