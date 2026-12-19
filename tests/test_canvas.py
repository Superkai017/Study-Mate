"""Tests for the Canvas client and the /due and /grades handlers.

No real network: urlopen is replaced with a fake that serves canned JSON.
"""

import io
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import pytest

from telegram_bot import canvas, handlers
from telegram_bot.config import Config

BASE = "https://canvas.test"
TOKEN = "fake-token"


class FakeResponse(io.BytesIO):
    def __init__(self, body, link=""):
        super().__init__(json.dumps(body).encode())
        self.headers = {"Link": link}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_urlopen(routes, seen=None):
    """routes maps URL path to a body, or to (body, link_header)."""

    def _urlopen(request, timeout=None):
        url = request.full_url
        if seen is not None:
            seen.append(request)
        parts = urlsplit(url)
        if parts.netloc != urlsplit(BASE).netloc:
            raise AssertionError(f"request sent to foreign host {parts.netloc}")
        route = routes[parts.path]
        if callable(route):
            route = route(parse_qs(parts.query))
        body, link = route if isinstance(route, tuple) else (route, "")
        return FakeResponse(body, link)

    return _urlopen


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


NOW = datetime.now(timezone.utc).replace(microsecond=0)


# --- Client --------------------------------------------------------------


def test_paginated_follows_next_link_and_sends_token(monkeypatch):
    seen = []
    routes = {
        "/api/v1/courses": lambda q: (
            ([{"id": 2}], "") if "page" in q
            else ([{"id": 1}], f'<{BASE}/api/v1/courses?page=2>; rel="next"')
        ),
    }
    monkeypatch.setattr(canvas, "urlopen", fake_urlopen(routes, seen))

    assert [c["id"] for c in canvas.get_courses(BASE, TOKEN)] == [1, 2]
    assert len(seen) == 2
    assert all(r.get_header("Authorization") == f"Bearer {TOKEN}" for r in seen)


def test_paginated_refuses_link_to_other_host(monkeypatch):
    seen = []
    routes = {"/api/v1/courses": ([{"id": 1}], '<https://evil.test/api/v1/courses?page=2>; rel="next"')}
    monkeypatch.setattr(canvas, "urlopen", fake_urlopen(routes, seen))

    with pytest.raises(ValueError, match="another host"):
        canvas.get_courses(BASE, TOKEN)
    assert len(seen) == 1  # token never sent to evil.test


def test_paginated_rejects_non_list(monkeypatch):
    monkeypatch.setattr(canvas, "urlopen", fake_urlopen({"/api/v1/courses": {"errors": []}}))
    with pytest.raises(ValueError):
        canvas.get_courses(BASE, TOKEN)


def _course_routes(assignments):
    return {
        "/api/v1/courses": [{"id": 7, "course_code": "COSC 331", "name": "Operating Systems"}],
        "/api/v1/courses/7/assignments": assignments,
    }


def test_upcoming_skips_submitted_undated_and_converts_to_utc(monkeypatch):
    due = NOW + timedelta(days=2)
    assignments = [
        {"name": "Lab 7", "due_at": iso(due), "submission": {"submitted_at": None}},
        {"name": "Done", "due_at": iso(due), "submission": {"submitted_at": iso(NOW)}},
        {"name": "No date", "due_at": None},
    ]
    monkeypatch.setattr(canvas, "urlopen", fake_urlopen(_course_routes(assignments)))

    result = canvas.get_upcoming_assignments(BASE, TOKEN)

    assert result == [canvas.Assignment("COSC 331", "Lab 7", due)]
    assert result[0].due_at.tzinfo == timezone.utc


def test_upcoming_asks_for_active_courses_and_future_bucket(monkeypatch):
    seen = []
    monkeypatch.setattr(canvas, "urlopen", fake_urlopen(_course_routes([]), seen))

    canvas.get_upcoming_assignments(BASE, TOKEN)

    queries = {urlsplit(r.full_url).path: parse_qs(urlsplit(r.full_url).query) for r in seen}
    assert queries["/api/v1/courses"]["enrollment_state"] == ["active"]
    assert queries["/api/v1/courses/7/assignments"]["bucket"] == ["future"]


def test_grades_keeps_only_graded_with_score(monkeypatch):
    graded_at = NOW - timedelta(days=1)
    assignments = [
        {"name": "Quiz 1", "points_possible": 20,
         "submission": {"workflow_state": "graded", "score": 18, "graded_at": iso(graded_at)}},
        {"name": "Pending", "points_possible": 10,
         "submission": {"workflow_state": "submitted", "score": None}},
        {"name": "Excused", "points_possible": 10,
         "submission": {"workflow_state": "graded", "score": None, "graded_at": iso(graded_at)}},
    ]
    monkeypatch.setattr(canvas, "urlopen", fake_urlopen(_course_routes(assignments)))

    assert canvas.get_grades(BASE, TOKEN) == [
        canvas.Grade("COSC 331", "Quiz 1", 18.0, 20.0, graded_at)
    ]


# --- Handlers ------------------------------------------------------------


def make_config(token=TOKEN):
    return Config(
        telegram_bot_token="tg",
        allowed_user_id=1,
        canvas_base_url=BASE,
        canvas_token=token,
        timezone=ZoneInfo("Asia/Phnom_Penh"),
    )


def make_update_context(config):
    update = SimpleNamespace(message=SimpleNamespace(reply_text=AsyncMock()))
    context = SimpleNamespace(bot_data={"config": config})
    return update, context


def replied(update):
    update.message.reply_text.assert_awaited_once()
    return update.message.reply_text.await_args.args[0]


@pytest.mark.asyncio
async def test_due_lists_sorted_in_local_time(monkeypatch):
    soon = datetime(2030, 1, 1, 1, 0, tzinfo=timezone.utc)  # 08:00 in Phnom Penh
    later = soon + timedelta(days=1)
    monkeypatch.setattr(canvas, "get_upcoming_assignments", lambda url, tok: [
        canvas.Assignment("B", "Later", later),
        canvas.Assignment("A", "Soon", soon),
    ])
    update, context = make_update_context(make_config())

    await handlers.due(update, context)

    text = replied(update)
    assert text.splitlines() == [
        "Upcoming deadlines",
        "Tue 01 Jan 08:00  A: Soon",
        "Wed 02 Jan 08:00  B: Later",
    ]


@pytest.mark.asyncio
async def test_due_without_token_does_not_call_canvas(monkeypatch):
    def boom(*args):
        raise AssertionError("Canvas called without a token")

    monkeypatch.setattr(canvas, "get_upcoming_assignments", boom)
    update, context = make_update_context(make_config(token=""))

    await handlers.due(update, context)

    assert "CANVAS_API_TOKEN" in replied(update)


@pytest.mark.parametrize(
    "error, expected",
    [
        (HTTPError(BASE, 401, "Unauthorized", None, None), "rejected the token"),
        (HTTPError(BASE, 500, "Server Error", None, None), "HTTP 500"),
        (URLError("offline"), "Could not reach Canvas"),
        (ValueError("bad"), "invalid response"),
    ],
)
@pytest.mark.asyncio
async def test_grades_replies_short_message_on_canvas_error(monkeypatch, error, expected):
    def fail(*args):
        raise error

    monkeypatch.setattr(canvas, "get_grades", fail)
    update, context = make_update_context(make_config())

    await handlers.grades(update, context)

    text = replied(update)
    assert expected in text
    assert TOKEN not in text


@pytest.mark.asyncio
async def test_grades_shows_latest_ten_newest_first(monkeypatch):
    base = datetime(2030, 1, 1, tzinfo=timezone.utc)
    grades = [canvas.Grade("C", f"G{i}", i, 10, base + timedelta(days=i)) for i in range(12)]
    monkeypatch.setattr(canvas, "get_grades", lambda url, tok: grades)
    update, context = make_update_context(make_config())

    await handlers.grades(update, context)

    lines = replied(update).splitlines()
    assert lines[0] == "Latest grades"
    assert len(lines) == 11
    assert lines[1].endswith("C G11: 11/10")
    assert lines[-1].endswith("C G2: 2/10")


def test_announcements_ask_active_courses_and_strip_html(monkeypatch):
    seen = []
    routes = {
        "/api/v1/courses": [{"id": 7, "course_code": "CSC 101"}],
        "/api/v1/announcements": [
            {"id": 1, "title": "Old", "message": "<p>a</p>", "posted_at": iso(NOW - timedelta(days=2)),
             "context_code": "course_7"},
            {"id": 2, "title": "New", "message": "<p>Quiz &amp; lab<br>moved</p>",
             "posted_at": iso(NOW), "context_code": "course_7"},
            {"id": 3, "title": "Draft", "posted_at": None, "context_code": "course_7"},
        ],
    }
    monkeypatch.setattr(canvas, "urlopen", fake_urlopen(routes, seen))
    items = canvas.get_announcements(BASE, TOKEN, days_back=7)

    assert [(a.id, a.course, a.title) for a in items] == [("2", "CSC 101", "New"), ("1", "CSC 101", "Old")]
    assert items[0].message == "Quiz & lab moved"
    query = parse_qs(urlsplit(seen[-1].full_url).query)
    assert query["context_codes[]"] == ["course_7"]


def test_course_totals_read_student_enrollment(monkeypatch):
    seen = []
    term = {"name": "Fall 2026", "start_at": "2026-08-20T00:00:00Z"}
    routes = {"/api/v1/courses": [
        {"id": 1, "course_code": "CSC 101", "term": term, "enrollments": [
            {"type": "student", "computed_current_score": 91.79, "computed_current_grade": "A-"}]},
        {"id": 2, "course_code": "MATH 201", "term": term, "enrollments": [
            {"type": "student", "computed_current_score": None}]},
        {"id": 3, "course_code": "TA 1", "term": term, "enrollments": [{"type": "ta"}]},
    ]}
    monkeypatch.setattr(canvas, "urlopen", fake_urlopen(routes, seen))
    totals = canvas.get_course_totals(BASE, TOKEN)

    assert totals == [
        canvas.CourseTotal("CSC 101", "Fall 2026", 91.79, "A-"),
        canvas.CourseTotal("MATH 201", "Fall 2026", None, None),
    ]
    query = parse_qs(urlsplit(seen[0].full_url).query)
    assert "total_scores" in query["include[]"]


def test_current_courses_fall_back_to_latest_term_between_terms(monkeypatch):
    old = {"name": "Spring 2026", "start_at": "2026-01-10T00:00:00Z"}
    new = {"name": "Fall 2026", "start_at": "2026-08-20T00:00:00Z"}
    all_courses = [
        {"id": 1, "course_code": "OLD 1", "term": old},
        {"id": 2, "course_code": "NEW 1", "term": new},
        {"id": 3, "course_code": "NEW 2", "term": new},
    ]

    def courses(query):
        return [] if query.get("enrollment_state") == ["active"] else all_courses

    monkeypatch.setattr(canvas, "urlopen", fake_urlopen({"/api/v1/courses": courses}))
    assert [c["course_code"] for c in canvas._current_courses(BASE, TOKEN)] == ["NEW 1", "NEW 2"]
