"""Your network: people you already know or are connected to, matched to the companies you're targeting.

Two sources, both your own data and both on your Mac:
- LinkedIn's official export of your connections (LinkedIn: Settings > Data privacy > Get a copy of your data >
  Connections). jobagent reads the Connections.csv file you save in data/; it never visits LinkedIn for this.
- People you add yourself (`outreach --add`): an IBM colleague, a UMass Amherst alum you met, a recruiter.

Saved in data/network.json. A warm tie beats any stranger: these are the first people the weekly session suggests.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import date
from pathlib import Path

from ..tracker import company_key

MANAGER = re.compile(r"\b(manager|head|director|lead|vp|vice president|cto|ceo|founder|co-founder|chief)\b", re.I)
RECRUITER = re.compile(r"\b(recruit|talent|sourcer|people partner|university relations|campus)\w*", re.I)


def person_id(name: str, company: str) -> str:
    return hashlib.sha256(f"{name.lower().strip()}|{company_key(company)}".encode()).hexdigest()[:12]


def role_from_position(position: str | None) -> str:
    """hiring_manager / recruiter / engineer, from a job title like "Engineering Manager" or "Technical Recruiter"."""
    position = position or ""
    if RECRUITER.search(position):
        return "recruiter"
    if MANAGER.search(position):
        return "hiring_manager"
    return "engineer"


def parse_connections(text: str) -> list[dict]:
    """LinkedIn's Connections.csv. It starts with a few "Notes:" lines before the real header row."""
    lines = text.lstrip("﻿").splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith("First Name")), None)
    if start is None:
        raise ValueError("This doesn't look like LinkedIn's Connections.csv (no 'First Name' header).")
    people = []
    for row in csv.DictReader(io.StringIO("\n".join(lines[start:]))):
        name = f"{(row.get('First Name') or '').strip()} {(row.get('Last Name') or '').strip()}".strip()
        company = (row.get("Company") or "").strip()
        if not name or not company:
            continue
        people.append({"id": person_id(name, company), "name": name, "company": company,
                       "position": (row.get("Position") or "").strip() or None,
                       "url": (row.get("URL") or "").strip() or None,
                       "email": (row.get("Email Address") or "").strip() or None,
                       "tie": "LinkedIn connection", "source": "linkedin_export",
                       "since": (row.get("Connected On") or "").strip() or None})
    return people


class Network:
    def __init__(self, path: Path):
        self.path = path
        self.people: dict[str, dict] = json.loads(path.read_text()) if path.exists() else {}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.people, indent=1, ensure_ascii=False))

    def import_connections(self, csv_path: Path) -> tuple[int, int]:
        """(added, updated). People you added by hand keep how you know them."""
        added = updated = 0
        for p in parse_connections(csv_path.read_text(encoding="utf-8", errors="replace")):
            old = self.people.get(p["id"])
            if old is None:
                self.people[p["id"]] = p
                added += 1
            else:
                old.update({k: v for k, v in p.items() if v and k not in ("tie", "source")})
                updated += 1
        self.save()
        return added, updated

    def add(self, name: str, company: str, how: str, *, position: str | None = None, email: str | None = None,
            url: str | None = None) -> dict:
        p = {"id": person_id(name, company), "name": name.strip(), "company": company.strip(), "position": position,
             "url": url, "email": email, "tie": how.strip(), "source": "added_by_you", "since": date.today().isoformat()}
        self.people[p["id"]] = {**self.people.get(p["id"], {}), **{k: v for k, v in p.items() if v}}
        self.save()
        return self.people[p["id"]]

    def at(self, company: str) -> list[dict]:
        """People at this company: exact company match, or one name inside the other ("Snowflake" / "Snowflake Inc.")."""
        key = company_key(company)
        if not key:
            return []
        out = []
        for p in self.people.values():
            k = company_key(p.get("company"))
            if k and (k == key or (len(min(k, key, key=len)) >= 4 and (f" {key} " in f" {k} " or f" {k} " in f" {key} "))):
                out.append(p)
        # Managers first (they can hire), then people added by hand (you know them), then the rest.
        return sorted(out, key=lambda p: (role_from_position(p.get("position")) != "hiring_manager",
                                          p.get("source") != "added_by_you", p["name"]))
