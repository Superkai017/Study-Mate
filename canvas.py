"""Check a Canvas API token and print the courses it can access.

Set CANVAS_API_TOKEN in the project .env file or shell environment, then run
python canvas.py [COURSE_ID [ASSIGNMENT_ID]]. CANVAS_BASE_URL can override the default school URL.
"""

import argparse
from collections import defaultdict
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit

# Shared Canvas client lives in the bot package (src/telegram_bot/canvas.py).
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from telegram_bot.canvas import (  # noqa: E402
    get_assignment,
    get_assignments,
    get_courses,
    get_submissions,
    is_graded,
)


DEFAULT_CANVAS_URL = "https://aupp.instructure.com"


def get_token():
    token = os.environ.get("CANVAS_API_TOKEN", "").strip()
    if token:
        return token

    dotenv_path = Path(__file__).with_name(".env")
    if not dotenv_path.is_file():
        return ""

    for line in dotenv_path.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.partition("=")
        if separator and key.strip() == "CANVAS_API_TOKEN":
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            return value
    return ""


def format_score(submission, points_possible):
    if not isinstance(submission, dict) or submission.get("score") is None:
        return "not graded"
    return f"{submission['score']}/{points_possible} ({submission.get('grade')})"


def print_courses(base_url, token):
    courses = get_courses(base_url, token)

    courses_by_term = defaultdict(list)
    term_start_dates = {}
    for course in courses:
        if not isinstance(course, dict):
            continue

        term = course.get("term")
        if isinstance(term, dict):
            term_name = term.get("name") or f"Term {term.get('id', 'unknown')}"
            term_start_dates[term_name] = term.get("start_at") or ""
        else:
            term_name = "Term unavailable"

        courses_by_term[term_name].append(course)

    print(
        f"Canvas API token accepted. Found {len(courses)} course(s), grouped by term:"
    )
    sorted_terms = sorted(
        courses_by_term,
        key=lambda name: (term_start_dates.get(name) or "9999", name.lower()),
    )
    for term_name in sorted_terms:
        print(f"\n{term_name}")
        for course in courses_by_term[term_name]:
            course_id = course.get("id", "unknown")
            name = course.get("name") or course.get("course_code") or "Unnamed course"
            print(f"  {course_id} - {name}")


def print_graded(base_url, token, course_id):
    assignments = [
        a for a in get_assignments(base_url, token, course_id) if isinstance(a, dict)
    ]
    graded = [a for a in assignments if is_graded(a)]

    print(f"Course {course_id}: {len(graded)} of {len(assignments)} assignment(s) graded.")
    for assignment in graded:
        score = format_score(assignment["submission"], assignment.get("points_possible"))
        print(f"  {assignment.get('id')} - {assignment.get('name')}: {score}")


def print_assignment(base_url, token, course_id, assignment_id):
    assignment = get_assignment(base_url, token, course_id, assignment_id)
    print(f"{assignment.get('name')} (id {assignment.get('id')})")
    print(f"  Due: {assignment.get('due_at') or 'no due date'}")
    print(f"  Points possible: {assignment.get('points_possible')}")
    print(f"  Your score: {format_score(assignment.get('submission'), assignment.get('points_possible'))}")

    try:
        submissions = get_submissions(base_url, token, course_id, assignment_id)
    except HTTPError as error:
        if error.code in (401, 403):
            print("  Submission list needs teacher or TA access; skipped.")
            return
        raise

    graded = [s for s in submissions if isinstance(s, dict) and s.get("workflow_state") == "graded"]
    print(f"  Submissions: {len(submissions)} total, {len(graded)} graded.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read data from Canvas.")
    parser.add_argument("course_id", nargs="?", type=int, help="list graded assignments in this course")
    parser.add_argument("assignment_id", nargs="?", type=int, help="show one assignment and its submissions")
    args = parser.parse_args(argv)

    base_url = os.environ.get("CANVAS_BASE_URL", DEFAULT_CANVAS_URL).strip()
    token = get_token()

    if not token:
        print(
            "Set CANVAS_API_TOKEN in your environment or project .env file.",
            file=sys.stderr,
        )
        return 2

    parsed_url = urlsplit(base_url)
    if parsed_url.scheme != "https" or not parsed_url.netloc:
        print("CANVAS_BASE_URL must be a valid HTTPS URL.", file=sys.stderr)
        return 2

    try:
        if args.assignment_id is not None:
            print_assignment(base_url, token, args.course_id, args.assignment_id)
        elif args.course_id is not None:
            print_graded(base_url, token, args.course_id)
        else:
            print_courses(base_url, token)
    except HTTPError as error:
        if error.code == 401:
            message = "Canvas rejected the token (unauthorized)."
        elif error.code == 403:
            message = "Access denied; the token may lack permission for this request."
        elif error.code == 404:
            message = "Canvas could not find that course or assignment."
        else:
            message = f"Canvas returned HTTP {error.code}."
        print(message, file=sys.stderr)
        return 1
    except URLError as error:
        print(f"Could not connect to Canvas: {error.reason}", file=sys.stderr)
        return 1
    except (json.JSONDecodeError, ValueError):
        print("Canvas returned an invalid response.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
