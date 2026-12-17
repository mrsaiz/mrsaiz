#!/usr/bin/env python3
"""Render a GitHub user's contribution calendar as light and dark SVG images.

The data comes from the GraphQL API, the same calendar the profile page draws.
With "Private contributions" enabled on the profile, activity in private
repositories (organizations included) is part of it as anonymous counts, so
only numbers are published, never repository or organization names.
"""

import datetime as dt
import json
import os
import sys
import urllib.request
from pathlib import Path

API = "https://api.github.com/graphql"
OUTPUT_DIR = Path(os.environ.get("OUTPUT_DIR", Path(__file__).resolve().parents[2] / "assets"))

CELL, GAP = 11, 3
PITCH = CELL + GAP
LEFT, TOP, RIGHT = 34, 78, 4
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI','Noto Sans',Helvetica,Arial,sans-serif"
NOTE = "Includes private contributions in organizations (counts only)"

LEVELS = {"NONE": 0, "FIRST_QUARTILE": 1, "SECOND_QUARTILE": 2, "THIRD_QUARTILE": 3, "FOURTH_QUARTILE": 4}
THEMES = {
    "light": {"text": "#1f2328", "muted": "#59636e", "cells": ["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"]},
    "dark": {"text": "#e6edf3", "muted": "#8b949e", "cells": ["#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"]},
}

CALENDAR_QUERY = """
query($login: String!) {
  user(login: $login) {
    createdAt
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount contributionLevel weekday } }
      }
    }
  }
}
"""


def graphql(query, variables, token):
    request = urllib.request.Request(
        API,
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "contributions-graph",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.load(response)
    if "errors" in payload:
        sys.exit(f"GraphQL errors: {payload['errors']}")
    return payload["data"]


def fetch(login, token):
    user = graphql(CALENDAR_QUERY, {"login": login}, token)["user"]
    if user is None:
        sys.exit(f"User {login!r} not found")
    calendar = user["contributionsCollection"]["contributionCalendar"]
    weeks = [week["contributionDays"] for week in calendar["weeks"] if week["contributionDays"]]

    # The API limits a collection to one year, so the lifetime total is summed per year.
    first_year, last_year = int(user["createdAt"][:4]), dt.date.today().year
    years = range(first_year, last_year + 1)
    fields = "\n".join(
        f'y{year}: contributionsCollection(from: "{year}-01-01T00:00:00Z", to: "{year}-12-31T23:59:59Z") '
        "{ contributionCalendar { totalContributions } }"
        for year in years
    )
    totals = graphql("query($login: String!) { user(login: $login) { %s } }" % fields, {"login": login}, token)["user"]
    since = sum(totals[f"y{year}"]["contributionCalendar"]["totalContributions"] for year in years)
    return weeks, calendar["totalContributions"], since, first_year


def month_labels(weeks):
    labels, previous = [], None
    for col, days in enumerate(weeks):
        first = dt.date.fromisoformat(days[0]["date"])
        if first.month != previous:
            labels.append((col, first.strftime("%b")))
            previous = first.month
    if len(labels) > 1 and labels[1][0] - labels[0][0] < 3:
        labels.pop(0)
    return labels


def render(theme, weeks, total, active, since, first_year):
    colors = THEMES[theme]
    grid_right = LEFT + len(weeks) * PITCH - GAP
    grid_bottom = TOP + 7 * PITCH - GAP
    width, height = grid_right + RIGHT, grid_bottom + 36
    muted = colors["muted"]

    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">',
        f'<title id="title">{total:,} contributions in the last year</title>',
        f'<desc id="desc">Calendar of daily GitHub contributions over the last year. {NOTE}.</desc>',
        f'<g font-family="{FONT}">',
        f'<text x="2" y="24" font-size="18" font-weight="600" fill="{colors["text"]}">'
        f"{total:,} contributions in the last year</text>",
        f'<text x="2" y="45" font-size="12" fill="{muted}">'
        f"{active} active days · {since:,} since joining in {first_year}</text>",
    ]

    for col, label in month_labels(weeks):
        svg.append(f'<text x="{LEFT + col * PITCH}" y="{TOP - 8}" font-size="10" fill="{muted}">{label}</text>')
    for row, label in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        svg.append(f'<text x="2" y="{TOP + row * PITCH + CELL - 1}" font-size="10" fill="{muted}">{label}</text>')

    for col, days in enumerate(weeks):
        for day in days:
            count = day["contributionCount"]
            date = dt.date.fromisoformat(day["date"])
            svg.append(
                f'<rect x="{LEFT + col * PITCH}" y="{TOP + day["weekday"] * PITCH}" width="{CELL}" height="{CELL}" '
                f'rx="2" fill="{colors["cells"][LEVELS[day["contributionLevel"]]]}">'
                f'<title>{count} contribution{"" if count == 1 else "s"} on {date:%B} {date.day}, {date.year}</title></rect>'
            )

    legend_y = grid_bottom + 24
    squares_x = grid_right - 36 - (5 * PITCH - GAP)
    svg.append(f'<text x="{LEFT}" y="{legend_y}" font-size="10" fill="{muted}">{NOTE}</text>')
    svg.append(f'<text x="{squares_x - 6}" y="{legend_y}" font-size="10" text-anchor="end" fill="{muted}">Less</text>')
    for i, color in enumerate(colors["cells"]):
        svg.append(
            f'<rect x="{squares_x + i * PITCH}" y="{legend_y - CELL + 1}" width="{CELL}" height="{CELL}" '
            f'rx="2" fill="{color}"/>'
        )
    svg.append(f'<text x="{grid_right}" y="{legend_y}" font-size="10" text-anchor="end" fill="{muted}">More</text>')
    svg.append("</g></svg>")
    return "\n".join(svg) + "\n"


def main():
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    login = os.environ.get("GITHUB_USER") or os.environ.get("GITHUB_REPOSITORY_OWNER")
    if not token or not login:
        sys.exit("GITHUB_TOKEN and GITHUB_USER (or GITHUB_REPOSITORY_OWNER) are required")

    weeks, total, since, first_year = fetch(login, token)
    active = sum(1 for days in weeks for day in days if day["contributionCount"] > 0)

    images = {theme: render(theme, weeks, total, active, since, first_year) for theme in THEMES}
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    for theme, svg in images.items():
        (OUTPUT_DIR / f"contributions-{theme}.svg").write_text(svg, encoding="utf-8")
    print(f"{login}: {total} contributions in the last year, {active} active days, {since} since {first_year}")


if __name__ == "__main__":
    main()
