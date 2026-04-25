# atlas-cli

A personal CLI for [U-M Atlas](https://atlas.ai.umich.edu/) that reuses your existing Chrome session instead of re-authenticating.

## Install

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
```

## Usage

```bash
# verify your Chrome session is readable and live against Atlas
atlas-cli whoami

# search (courses, instructors, majors)
atlas-cli search "machine learning"
atlas-cli search "ringenberg" --kind instructor
atlas-cli search "computer science" --kind major

# course detail: grades, prereqs, sequence
atlas-cli course EECS 281
atlas-cli course EECS 281 --term 2610   # +per-instructor evals for a term
atlas-cli course EECS 281 --format json # full embedded dataset

# section table
atlas-cli sections EECS 281 --term 2610

# instructor lookup by uniqname or name
atlas-cli instructor jringenb
atlas-cli instructor ringenberg --search

# your own completed courses
atlas-cli completed
```

Global flags:
- `--format {human,json,table}` (default `human`) — choose output style; `json` is pipe-friendly
- `--browser {chrome,brave,arc,edge,firefox}` (default `chrome`)

## Term codes

Atlas uses 4-digit numeric term codes. Recent ones:
| code | term |
|------|------|
| 2610 | Fall 2026 |
| 2570 | Winter 2026 |
| 2560 | Fall 2025 |
| 2520 | Winter 2025 |
| 2510 | Fall 2024 |

## How auth works

Atlas uses Shibboleth SAML SSO. After you log in via Chrome, atlas.ai.umich.edu drops a `sessionid` cookie on the domain. This tool reads that cookie directly from Chrome's cookie store (with a one-time macOS Keychain prompt the first time the Python binary asks). No credentials are ever seen or stored by this tool.

On session expiry (Atlas IdP session is ~10h), any command will print `auth error: session expired`. Log in via Chrome again and re-run. Duo 2FA is not automated.

## How it works under the hood

Atlas is a server-rendered Django + Vue 3 app. The course detail page embeds all course data as `<script type="application/json" id="...">` blobs (course-code-data, current-term-data, course-info-details, course-props-data, course-syllabi-data, cached-course-data). `atlas-cli course` scrapes those blobs instead of chasing individual XHR endpoints. Search endpoints (`/api/courses/`, `/instructors/api/instructorlist/`) and section data (`/api/section-table-data/{CODE}/{TERM}/`) are true JSON APIs.

## Legal

Atlas's [Terms](https://atlas.ai.umich.edu/legal/) prohibit reverse-engineering. This tool is for **personal single-user access only** — do not redistribute fetched data.
