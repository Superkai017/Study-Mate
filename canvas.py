"""Check a Canvas API token and print the courses it can access.

Set CANVAS_API_TOKEN in the project .env file or shell environment, then run
python view.py. CANVAS_BASE_URL can override the default school URL.
"""

from collections import defaultdict
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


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


def get_courses(base_url, token):
    courses = []
    page = 1

    while True:
        query = urlencode({"per_page": 100, "page": page, "include[]": "term"})
        request = Request(
            f"{base_url.rstrip('/')}/api/v1/courses?{query}",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urlopen(request, timeout=20) as response:
            page_courses = json.load(response)

        if not isinstance(page_courses, list):
            raise ValueError("Canvas returned an unexpected response.")

        courses.extend(page_courses)
        if len(page_courses) < 100:
            return courses
        page += 1


def main():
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
        courses = get_courses(base_url, token)
    except HTTPError as error:
        if error.code == 401:
            message = "Canvas rejected the token (unauthorized)."
        elif error.code == 403:
            message = "Access denied; the token may lack permission to list courses."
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())