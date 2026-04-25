"""High-level wrapper around Atlas's real endpoints.

Atlas is a Django + Vue 3 site. Course pages are server-rendered and embed all
course data as <script type="application/json" id="..."> blobs, which Vue
hydrates from on the client. We do the same: scrape the embedded JSON instead
of hitting a (mostly non-existent) per-course JSON API.

Endpoints (verified live):

  Public (unauth, JSON):
    GET /api/courses/?search=Q            - course index (flat list)
    GET /api/courses/browse/              - paginated {results,count,next,previous}
    GET /api/majorlist/?search=Q          - majors
    GET /instructors/api/instructorlist/?search=Q

  Auth-only (session cookie):
    GET /api/completed-courses.json       - your own completed courses
    GET /course/{CODE}/                   - full course HTML page with embedded JSON
    GET /courses/{CODE}/{TERM}/course-instructors.json - per-instructor evals
    GET /api/section-table-data/{CODE}/[{TERM}/] - section roster
    GET /api/sections/{id}/info/?course_id={cid} - section detail
    GET /instructor/{uniqname}/stats.json
    GET /instructor/{uniqname}/course-data.json
    GET /instructor/{uniqname}/current-courses.json
    GET /instructor/{uniqname}/school-affiliation.json
    GET /instructor/{uniqname}/student-level.json
    GET /instructor/{uniqname}/students-taught.json
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from atlas_cli.errors import AuthError, NotFoundError
from atlas_cli.models import Course, Instructor, Major

# Script blocks embedded in /course/{CODE}/ we parse:
#   course-code-data     {subject, catalog_number, compact, spaced, presentation}
#   current-term-data    bare int, e.g. 2610 (current/default term code)
#   course-info-details  {course_id, start_term_code, end_term_code, start_term_name, end_term_name}
#   course-props-data    list of per-term offerings (title, description, prereqs, credits, etc.)
#   course-syllabi-data  list of syllabus links
#   cached-course-data   grades, sequence, eval_summary, student_levels, school_affiliation, degrees
COURSE_SCRIPT_IDS = (
    "course-code-data",
    "current-term-data",
    "course-info-details",
    "course-props-data",
    "course-syllabi-data",
    "cached-course-data",
)

_SCRIPT_TAG_RE = re.compile(r"<script\b([^>]*?)>(.*?)</script>", re.DOTALL)
_ATTR_RE = re.compile(r'(\w+)=["\']([^"\']*)["\']')


def _check_auth(r: httpx.Response) -> None:
    """Raise AuthError if Atlas redirected us to the login page."""
    if r.status_code in (302, 303) and "/accounts/login/" in r.headers.get("location", ""):
        raise AuthError(
            "session expired — log in to https://atlas.ai.umich.edu/ and re-run."
        )


def _raise_for_status(r: httpx.Response) -> None:
    _check_auth(r)
    if r.status_code == 404:
        raise NotFoundError(f"404 {r.request.url}")
    r.raise_for_status()


def _follow_same_origin(client: httpx.Client, r: httpx.Response, max_hops: int = 3) -> httpx.Response:
    """Follow same-origin redirects manually, checking each hop for login-redirect."""
    for _ in range(max_hops):
        if r.status_code not in (301, 302, 303, 307, 308):
            return r
        loc = r.headers.get("location", "")
        if not loc:
            return r
        _check_auth(r)
        # httpx will resolve relative vs absolute against base_url automatically
        r = client.get(loc)
    return r


def _extract_embedded_json(html: str) -> dict[str, Any]:
    """Pull every <script type=application/json id=...> block out of the page.

    Parses script tag attributes order-agnostically (Atlas emits `id` before `type`).
    """
    blocks: dict[str, Any] = {}
    for m in _SCRIPT_TAG_RE.finditer(html):
        attrs = dict(_ATTR_RE.findall(m.group(1)))
        if attrs.get("type") != "application/json":
            continue
        sid = attrs.get("id")
        if not sid:
            continue
        body = m.group(2).strip()
        if not body:
            continue
        try:
            blocks[sid] = json.loads(body)
        except json.JSONDecodeError:
            continue
    return blocks


class AtlasClient:
    def __init__(self, http: httpx.Client) -> None:
        self.http = http

    def _get_json(self, path: str, **kwargs: Any) -> Any:
        r = self.http.get(path, **kwargs)
        r = _follow_same_origin(self.http, r)
        _raise_for_status(r)
        return r.json()

    def _get_html(self, path: str, **kwargs: Any) -> str:
        r = self.http.get(path, **kwargs)
        r = _follow_same_origin(self.http, r)
        _raise_for_status(r)
        return r.text

    # -- search (public, no auth required) --

    def search_courses(self, query: str) -> list[Course]:
        data = self._get_json("/api/courses/", params={"search": query})
        return [Course.from_api(d) for d in data]

    def search_majors(self, query: str) -> list[Major]:
        data = self._get_json("/api/majorlist/", params={"search": query})
        return [Major.from_api(d) for d in data]

    def search_instructors(self, query: str) -> list[Instructor]:
        data = self._get_json("/instructors/api/instructorlist/", params={"search": query})
        return [Instructor.from_api(d) for d in data]

    def browse_courses(self, page: int = 1, page_size: int | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"page": page}
        if page_size is not None:
            params["page_size"] = page_size
        return self._get_json("/api/courses/browse/", params=params)

    # -- per-course (auth required) --

    def course(self, code: str) -> dict[str, Any]:
        """Fetch and parse the course page, returning every embedded JSON block.

        Keys correspond to script `id`s on the page — see COURSE_SCRIPT_IDS.
        """
        html = self._get_html(f"/course/{code}/")
        blocks = _extract_embedded_json(html)
        if not blocks:
            raise NotFoundError(
                f"no embedded JSON in /course/{code}/ — page likely doesn't exist or schema changed."
            )
        return blocks

    def course_instructors(self, code: str, term: int) -> dict[str, Any]:
        """Per-instructor evaluations for a course in a given term.

        Returns {can_view_sets: bool, instructor_data: [...]}.
        """
        return self._get_json(f"/courses/{code}/{term}/course-instructors.json")

    # -- sections --

    def section_table(
        self,
        code: str,
        term: int | None = None,
        course_id: str | None = None,
    ) -> dict[str, Any]:
        path = f"/api/section-table-data/{code}/"
        params: dict[str, Any] = {}
        if term is not None:
            path = f"/api/section-table-data/{code}/{term}/"
            if course_id:
                params["course_id"] = course_id
        return self._get_json(path, params=params)

    def section_info(self, section_id: str, course_id: str) -> dict[str, Any]:
        return self._get_json(
            f"/api/sections/{section_id}/info/", params={"course_id": course_id}
        )

    # -- instructor (auth required) --

    def instructor_stats(self, uniqname: str) -> dict[str, Any]:
        return self._get_json(f"/instructor/{uniqname}/stats.json")

    def instructor_course_data(self, uniqname: str) -> Any:
        return self._get_json(f"/instructor/{uniqname}/course-data.json")

    def instructor_current_courses(self, uniqname: str) -> Any:
        return self._get_json(f"/instructor/{uniqname}/current-courses.json")

    def instructor_school_affiliation(self, uniqname: str) -> Any:
        return self._get_json(f"/instructor/{uniqname}/school-affiliation.json")

    def instructor_student_level(self, uniqname: str) -> Any:
        return self._get_json(f"/instructor/{uniqname}/student-level.json")

    def instructor_students_taught(self, uniqname: str) -> Any:
        return self._get_json(f"/instructor/{uniqname}/students-taught.json")

    # -- user-specific --

    def completed_courses(self) -> Any:
        return self._get_json("/api/completed-courses.json")
