"""Canvas REST API client for the bot and for the root canvas.py script.

Calls are blocking (urllib). Async code must run them in a thread,
for example with asyncio.to_thread.

All datetimes returned are timezone-aware UTC.
"""

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class Assignment:
    course: str
    title: str
    due_at: datetime


@dataclass(frozen=True)
class Grade:
    course: str
    title: str
    score: float
    points_possible: float
    graded_at: datetime


@dataclass(frozen=True)
class CourseTotal:
    course: str
    term: str
    score: float | None  # current total in percent; None when Canvas hides it
    grade: str | None  # letter grade, if the course uses a grading scheme


@dataclass(frozen=True)
class Announcement:
    id: str
    course: str
    title: str
    message: str  # plain text, HTML removed
    posted_at: datetime


# --- Low-level HTTP -------------------------------------------------------


def _get_json(url, token):
    request = Request(url, headers={"Authorization": f"Bearer {token}"})
    with urlopen(request, timeout=20) as response:
        return json.load(response), response.headers.get("Link", "")


def _next_link(link_header):
    for part in link_header.split(","):
        url, _, params = part.partition(";")
        if 'rel="next"' in params:
            return url.strip().strip("<>")
    return None


def _get_paginated(base_url, token, path, params=None):
    """Fetch every page of a Canvas list endpoint by following Link headers."""
    query = urlencode({"per_page": 100, **(params or {})}, doseq=True)
    url = f"{base_url.rstrip('/')}/api/v1/{path}?{query}"
    host = urlsplit(base_url).netloc
    items = []

    while url:
        page, link_header = _get_json(url, token)
        if not isinstance(page, list):
            raise ValueError("Canvas returned an unexpected response.")
        items.extend(page)

        url = _next_link(link_header)
        # Never send the token to a host other than the configured Canvas.
        if url and urlsplit(url).netloc != host:
            raise ValueError("Canvas pagination pointed to another host.")
    return items


# --- Raw endpoints --------------------------------------------------------


def get_courses(base_url, token, active_only=False):
    params = {"include[]": ["term", "total_scores"]}
    if active_only:
        params["enrollment_state"] = "active"
    return _get_paginated(base_url, token, "courses", params)


def get_assignments(base_url, token, course_id, bucket=None):
    """List a course's assignments, with the current user's submission."""
    params = {"include[]": "submission", "order_by": "due_at"}
    if bucket:
        params["bucket"] = bucket
    return _get_paginated(base_url, token, f"courses/{course_id}/assignments", params)


def get_submissions(base_url, token, course_id, assignment_id):
    """List all submissions for an assignment. Needs teacher or TA access."""
    return _get_paginated(
        base_url,
        token,
        f"courses/{course_id}/assignments/{assignment_id}/submissions",
    )


def get_assignment(base_url, token, course_id, assignment_id):
    url = (
        f"{base_url.rstrip('/')}/api/v1/courses/{course_id}"
        f"/assignments/{assignment_id}?include[]=submission"
    )
    assignment, _ = _get_json(url, token)
    if not isinstance(assignment, dict):
        raise ValueError("Canvas returned an unexpected response.")
    return assignment


def is_graded(assignment):
    submission = assignment.get("submission")
    return isinstance(submission, dict) and submission.get("workflow_state") == "graded"


# --- Bot-facing helpers ---------------------------------------------------


def _parse_time(value):
    """Parse a Canvas ISO 8601 timestamp ("2026-12-20T16:59:59Z") to UTC."""
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def _course_label(course):
    return course.get("course_code") or course.get("name") or f"Course {course.get('id')}"


def _term_start(course):
    return (course.get("term") or {}).get("start_at") or ""


def _current_courses(base_url, token):
    """Courses of the current term.

    Between terms Canvas reports no active courses, so fall back to the
    courses of the most recent term.
    """
    active = [c for c in get_courses(base_url, token, active_only=True) if isinstance(c, dict)]
    if active:
        return active
    courses = [c for c in get_courses(base_url, token) if isinstance(c, dict)]
    if not courses:
        return []
    latest = max(_term_start(c) for c in courses)
    return [c for c in courses if _term_start(c) == latest]


def get_upcoming_assignments(base_url, token):
    """Assignments in active courses that are due in the future and not yet submitted."""
    result = []
    for course in _current_courses(base_url, token):
        for item in get_assignments(base_url, token, course["id"], bucket="future"):
            if not isinstance(item, dict):
                continue
            due_at = _parse_time(item.get("due_at"))
            if due_at is None:
                continue
            submission = item.get("submission")
            if isinstance(submission, dict) and submission.get("submitted_at"):
                continue
            result.append(Assignment(_course_label(course), item.get("name") or "Untitled", due_at))
    return result


def get_grades(base_url, token):
    """Graded assignments in active courses, with score and grading time."""
    result = []
    for course in _current_courses(base_url, token):
        for item in get_assignments(base_url, token, course["id"]):
            if not isinstance(item, dict) or not is_graded(item):
                continue
            submission = item["submission"]
            graded_at = _parse_time(submission.get("graded_at"))
            if submission.get("score") is None or graded_at is None:
                continue
            result.append(
                Grade(
                    course=_course_label(course),
                    title=item.get("name") or "Untitled",
                    score=float(submission["score"]),
                    points_possible=float(item.get("points_possible") or 0),
                    graded_at=graded_at,
                )
            )
    return result


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def html_to_text(html):
    parser = _TextExtractor()
    parser.feed(html or "")
    return " ".join(" ".join(parser.parts).split())


def get_announcements(base_url, token, days_back=14):
    """Announcements in active courses from the last `days_back` days, newest first."""
    labels = {f"course_{c['id']}": _course_label(c) for c in _current_courses(base_url, token)}
    if not labels:
        return []
    now = datetime.now(timezone.utc)
    params = {
        "context_codes[]": list(labels),
        "start_date": (now - timedelta(days=days_back)).date().isoformat(),
        "end_date": (now + timedelta(days=1)).date().isoformat(),
    }
    result = []
    for item in _get_paginated(base_url, token, "announcements", params):
        if not isinstance(item, dict):
            continue
        posted_at = _parse_time(item.get("posted_at"))
        if posted_at is None:
            continue
        result.append(
            Announcement(
                id=str(item["id"]),
                course=labels.get(item.get("context_code"), ""),
                title=item.get("title") or "Untitled",
                message=html_to_text(item.get("message")),
                posted_at=posted_at,
            )
        )
    return sorted(result, key=lambda a: a.posted_at, reverse=True)


def get_course_totals(base_url, token, all_terms=False):
    """Current total score (percent) per course, as Canvas computes it.

    Courses of the current term by default; every course with `all_terms`.
    """
    courses = (
        [c for c in get_courses(base_url, token) if isinstance(c, dict)]
        if all_terms
        else _current_courses(base_url, token)
    )
    result = []
    for course in sorted(courses, key=_term_start, reverse=True):
        student = next(
            (e for e in course.get("enrollments") or [] if e.get("type") == "student"), None
        )
        if student is None:
            continue
        score = student.get("computed_current_score")
        result.append(
            CourseTotal(
                course=_course_label(course),
                term=(course.get("term") or {}).get("name") or "",
                score=float(score) if score is not None else None,
                grade=student.get("computed_current_grade"),
            )
        )
    return result
