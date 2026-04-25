"""Typer CLI entrypoint."""

from __future__ import annotations

import functools
import inspect
from dataclasses import asdict
from typing import Annotated, Optional

import httpx
import typer

from atlas_cli import __version__
from atlas_cli.auth import build_client, load_cookies, verify_session
from atlas_cli.client import AtlasClient
from atlas_cli.errors import AtlasError, AuthError, NotFoundError
from atlas_cli.output import Format, console, emit_json, emit_table, err_console

app = typer.Typer(
    name="atlas-cli",
    help="CLI for U-M Atlas (atlas.ai.umich.edu) that reuses your Chrome session.",
    no_args_is_help=True,
    add_completion=False,
)


BrowserOpt = Annotated[str, typer.Option("--browser", help="Browser to pull cookies from.")]
FormatOpt = Annotated[Format, typer.Option("--format", "-f", help="Output format.")]


def _client(browser: str) -> AtlasClient:
    return AtlasClient(build_client(browser=browser))  # type: ignore[arg-type]


def _handle(fn):
    """Catch domain errors and exit with a stable non-zero code.

    Preserves the wrapped function's signature so Typer's introspection still works.
    """

    @functools.wraps(fn)
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except AuthError as e:
            err_console.print(f"[red]auth error:[/red] {e}")
            raise typer.Exit(2) from None
        except NotFoundError as e:
            err_console.print(f"[red]not found:[/red] {e}")
            raise typer.Exit(3) from None
        except httpx.HTTPStatusError as e:
            err_console.print(f"[red]HTTP {e.response.status_code}:[/red] {e.request.url}")
            raise typer.Exit(4) from None
        except AtlasError as e:
            err_console.print(f"[red]error:[/red] {e}")
            raise typer.Exit(1) from None

    wrapper.__signature__ = inspect.signature(fn)  # type: ignore[attr-defined]
    return wrapper


# -- commands --

@app.command()
def version() -> None:
    """Show atlas-cli version."""
    console.print(f"atlas-cli {__version__}")


@app.command()
@_handle
def whoami(browser: BrowserOpt = "chrome") -> None:
    """Verify your browser session is live against Atlas."""
    jar = load_cookies(browser)  # type: ignore[arg-type]
    names = sorted({c.name for c in jar if "atlas.ai.umich.edu" in (c.domain or "")})
    with build_client(browser=browser) as http:  # type: ignore[arg-type]
        status = verify_session(http)
        completed = AtlasClient(http).completed_courses()
    console.print(f"[green]session OK[/green] via {browser}")
    console.print(f"  verified against : {status['endpoint']}")
    console.print(f"  cookies present  : {', '.join(names)}")
    if isinstance(completed, list):
        console.print(f"  completed courses: {len(completed)}")


@app.command()
@_handle
def login(browser: BrowserOpt = "chrome") -> None:
    """Alias for `whoami` — logging in happens in your browser."""
    err_console.print(
        "[dim]login happens in your browser. This just verifies the cookie is readable.[/dim]"
    )
    whoami(browser=browser)


@app.command()
@_handle
def search(
    query: Annotated[str, typer.Argument(help="Search query.")],
    kind: Annotated[
        str, typer.Option("--kind", "-k", help="What to search: course, instructor, major.")
    ] = "course",
    limit: Annotated[int, typer.Option("--limit", "-n", help="Max rows to show.")] = 25,
    browser: BrowserOpt = "chrome",
    format: FormatOpt = Format.human,
) -> None:
    """Search Atlas for courses, instructors, or majors."""
    c = _client(browser)
    if kind == "course":
        results = [asdict(x) for x in c.search_courses(query)[:limit]]
        for r in results:
            r["offered_terms"] = ", ".join(str(t) for t in r.get("offered_terms", [])[:6]) + (
                " …" if len(r.get("offered_terms", [])) > 6 else ""
            )
        cols = ["course_code_spaced", "title", "offered_terms"]
    elif kind == "instructor":
        rows = c.search_instructors(query)[:limit]
        results = [{"name": r.display_name, "uniqname": r.username} for r in rows]
        cols = ["name", "uniqname"]
    elif kind == "major":
        results = [asdict(x) for x in c.search_majors(query)[:limit]]
        for r in results:
            r.pop("raw", None)
        cols = ["description"]
    else:
        raise typer.BadParameter(f"unknown kind: {kind}")

    _emit(results, cols, format, empty="no matches")


@app.command()
@_handle
def course(
    subject: Annotated[str, typer.Argument(help="Subject, e.g. EECS.")],
    number: Annotated[str, typer.Argument(help="Course number, e.g. 281.")],
    term: Annotated[
        Optional[int],
        typer.Option("--term", "-t", help="Also fetch per-instructor evaluations for this term."),
    ] = None,
    browser: BrowserOpt = "chrome",
    format: FormatOpt = Format.human,
) -> None:
    """Fetch course detail (grades, prereqs, sequence, evals).

    Course data is extracted from <script id=...> blocks on /course/{CODE}/, since
    Atlas server-renders the page with all data embedded.
    """
    code = f"{subject.upper()}{number}"
    c = _client(browser)
    data = c.course(code)
    if term is not None:
        try:
            data["course_instructors"] = c.course_instructors(code, term)
        except NotFoundError:
            data["course_instructors"] = None

    if format == Format.json:
        emit_json(data)
        return

    _render_course_human(code, data)


def _render_course_human(code: str, data: dict) -> None:
    cc = data.get("course-code-data") or {}
    props = data.get("course-props-data") or []
    info = data.get("course-info-details") or {}
    current_term = data.get("current-term-data")
    cached = data.get("cached-course-data") or {}

    title, latest_desc, latest_prereqs, latest_credits = "", "", "", ""
    if isinstance(props, list) and props:
        latest = props[-1]
        title = latest.get("title", "")
        latest_desc = (latest.get("description") or "").strip()
        latest_prereqs = (latest.get("enforced_prereqs") or "").strip()
        mi, ma = latest.get("min_credits"), latest.get("max_credits")
        if mi is not None:
            latest_credits = f"{mi}" if mi == ma else f"{mi}–{ma}"

    console.rule(f"[bold]{cc.get('spaced', code)}[/bold] — {title}")
    if latest_credits:
        console.print(f"[dim]credits:[/dim] {latest_credits}  "
                      f"[dim]offered since:[/dim] {info.get('start_term_name','?')}  "
                      f"[dim]current term:[/dim] {current_term}")
    if latest_desc:
        console.print()
        console.print(latest_desc)
    if latest_prereqs:
        console.print()
        console.print(f"[bold]Prereqs:[/bold] {latest_prereqs}")

    # grades
    grades_block = cached.get("grades") or {}
    gd = grades_block.get("grades") or []
    if gd:
        console.print("\n[bold]Grade distribution[/bold] (all-time average):")
        for g in gd:
            pct = (g.get("percentage") or 0) * 100
            bar = "█" * int(pct / 2)
            console.print(f"  {g.get('grade','?'):>3}  {pct:5.1f}%  [cyan]{bar}[/cyan]")

    # enrollment totals — only render if scalar
    total = cached.get("totalenrollment")
    if isinstance(total, (int, float)):
        console.print(f"\n[bold]Total enrollment (5yr):[/bold] {total:,}")

    # sequence — entries are {name, value, url}; value is co-occurrence fraction
    for key, label in [
        ("commonly_taken_before", "Taken before"),
        ("commonly_taken_with", "Taken with"),
        ("commonly_taken_after", "Taken after"),
    ]:
        seq = cached.get(key) or []
        if isinstance(seq, list) and seq:
            top = seq[:6]
            parts = [f"{s.get('name')} ({s.get('value',0)*100:.0f}%)" for s in top if s.get("name")]
            if parts:
                console.print(f"\n[bold]{label}:[/bold] {', '.join(parts)}")

    # instructors if fetched — entries have full_name, username, terms_taught, evaluations[...]
    ci = data.get("course_instructors")
    if isinstance(ci, dict) and ci.get("instructor_data"):
        console.print(f"\n[bold]Instructors ({len(ci['instructor_data'])}):[/bold]")
        for i in ci["instructor_data"][:10]:
            name = i.get("full_name", "?")
            uniq = i.get("username", "")
            recent = i.get("most_recent_term_desc", "")
            terms = i.get("terms_taught", "?")
            console.print(f"  - {name} ({uniq}) — {terms} terms, last: {recent}")

    console.print("\n[dim]use --format json for the full embedded dataset.[/dim]")


@app.command()
@_handle
def sections(
    subject: Annotated[str, typer.Argument()],
    number: Annotated[str, typer.Argument()],
    term: Annotated[Optional[int], typer.Option("--term", "-t")] = None,
    course_id: Annotated[Optional[str], typer.Option("--course-id")] = None,
    browser: BrowserOpt = "chrome",
    format: FormatOpt = Format.human,
) -> None:
    """Fetch the section table for a course, optionally filtered by term."""
    code = f"{subject.upper()}{number}"
    c = _client(browser)
    data = c.section_table(code, term=term, course_id=course_id)
    if format == Format.json:
        emit_json(data)
        return
    secs = data.get("sections") if isinstance(data, dict) else None
    if not secs:
        console.print_json(data=data)
        return
    rows = []
    for s in secs:
        meeting = s.get("Meeting") or {}
        instrs = s.get("ClassInstructors") or []
        instr_names = ", ".join(i.get("InstrName", "") for i in instrs if i.get("InstrName"))
        days = meeting.get("Days", "") if isinstance(meeting, dict) else ""
        times = meeting.get("Times", "") if isinstance(meeting, dict) else ""
        rows.append(
            {
                "sec": s.get("SectionNumber", ""),
                "type": s.get("SectionType", ""),
                "mode": s.get("InstructionMode", ""),
                "status": s.get("EnrollmentStatus", ""),
                "enrolled": f"{s.get('EnrollmentTotal','?')}/{s.get('EnrollmentCapacity','?')}",
                "instructor": instr_names,
                "when": f"{days} {times}".strip(),
            }
        )
    emit_table(rows, ["sec", "type", "mode", "status", "enrolled", "instructor", "when"])


@app.command()
@_handle
def instructor(
    uniqname: Annotated[str, typer.Argument(help="Uniqname (e.g. jringenb) or search term.")],
    search: Annotated[
        bool,
        typer.Option("--search", help="Treat the argument as a search query, not a uniqname."),
    ] = False,
    browser: BrowserOpt = "chrome",
    format: FormatOpt = Format.human,
) -> None:
    """Look up an instructor by uniqname (or search names with --search)."""
    c = _client(browser)
    if search:
        rows = c.search_instructors(uniqname)
        results = [{"name": r.display_name, "uniqname": r.username} for r in rows]
        _emit(results, ["name", "uniqname"], format, empty="no instructors match")
        return

    stats = c.instructor_stats(uniqname)
    data = {"uniqname": uniqname, "stats": stats}
    if format == Format.json:
        emit_json(data)
        return
    console.rule(f"[bold]{uniqname}[/bold]")
    for period, label in [("last_5_years", "Last 5 years"), ("all_time", "All time")]:
        s = stats.get(period) or {}
        console.print(
            f"  {label:14} students={s.get('students_taught','?')}  "
            f"terms={s.get('terms_taught','?')}  courses={s.get('courses_taught','?')}"
        )


@app.command(name="completed")
@_handle
def completed_cmd(
    browser: BrowserOpt = "chrome",
    format: FormatOpt = Format.human,
) -> None:
    """Show your own completed courses."""
    c = _client(browser)
    data = c.completed_courses()
    if format == Format.json:
        emit_json(data)
        return
    if isinstance(data, list):
        rows = [
            {
                "course": d.get("course_code", ""),
                "term": d.get("term", ""),
                "term_name": d.get("term_name", ""),
            }
            for d in data
        ]
        emit_table(rows, ["course", "term", "term_name"])
    else:
        console.print_json(data=data)


def _emit(rows: list[dict], cols: list[str], format: Format, empty: str = "no results") -> None:
    if format == Format.json:
        emit_json(rows)
        return
    if not rows:
        console.print(f"[dim]{empty}[/dim]")
        return
    emit_table(rows, cols)


if __name__ == "__main__":
    app()
