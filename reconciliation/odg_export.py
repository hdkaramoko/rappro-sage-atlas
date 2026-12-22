"""Préparation sur disque : mémoire bornée à un projet pour la cascade ODG."""

import json
import logging
import sqlite3
from contextlib import closing
from tempfile import TemporaryDirectory
from pathlib import Path
from reconciliation.performance import Phase

from reconciliation_contract.odg import identifier
from reconciliation_contract.odg_plan import build_plan, population


def iter_plans(atlas, records, *, enabled=True):
    with TemporaryDirectory(prefix="odg-plan-") as directory:
        with closing(sqlite3.connect(Path(directory) / "sources.sqlite3")) as db:
            logging.info("Préparation des inventaires canoniques ODG sur disque")
            preparation = Phase("Inventaires ODG sur disque", level=2)
            db.execute("CREATE TABLE sources (project TEXT, kind TEXT, data TEXT)")
            db.execute("CREATE INDEX project_kind ON sources(project, kind)")
            codes, projects = set(), set()
            atlas_count = sage_count = 0
            for a in atlas:
                db.execute("INSERT INTO sources VALUES (?, 'atlas', ?)",
                           (a["project_code"], json.dumps(a, ensure_ascii=False)))
                if population(a):
                    projects.add(a["project_code"])
                    code = identifier(a.get("sage_third_party_code"))
                    if code:
                        codes.add(code)
                atlas_count += 1
                preparation.tick(atlas_count)
            for r in records:
                db.execute("INSERT INTO sources VALUES (?, 'sage', ?)",
                           (r["entry"]["project_code"], json.dumps(r, ensure_ascii=False)))
                sage_count += 1
                preparation.tick(atlas_count + sage_count)
            preparation.finish(atlas_count + sage_count)
            plans = Phase("Plans ODG exportés", total=len(projects), unit="projets", level=2)
            for number, project in enumerate(sorted(projects), 1):
                rows = {kind: [json.loads(row[0]) for row in db.execute(
                    "SELECT data FROM sources WHERE project=? AND kind=? ORDER BY rowid", (project, kind))]
                    for kind in ("atlas", "sage")}
                yield build_plan(project, rows["atlas"], rows["sage"], sorted(codes), enabled=enabled)
                plans.tick(number)
            plans.finish(len(projects))
