"""Publication read-ahead bounded by proposal count and Atlas line count.

Caches belong to one batch inside the existing publication transaction. No
decisions are captured during staging. New source rows are inserted in bulk;
decision writes retain their order and the enclosing transaction.
"""

import json
from collections import defaultdict

from django.db.models import Q
from imports_app.services import _parse_new, build_business_key
from projects.models import Project

from .models import CampaignReview, LineReview, ReconciliationTransaction


class ProposalBatch:
    def __init__(self, proposals, numbers):
        self.proposals = proposals
        self.numbers = numbers
        self.loaded = False

    def load(self, campaign, previous, normalize, key, *, extended, ods_label_policy, projects):
        if self.loaded:
            return
        self.loaded = True
        parsed = [
            normalize(raw, extended=extended, ods_label_policy=ods_label_policy)
            for payload in self.proposals
            for raw in payload.get("atlas", [])
        ]
        self.inventory = dict(
            campaign.inventory.filter(business_key__in=[key(data) for data in parsed]).values_list(
                "business_key", "data"
            )
        )
        sources = defaultdict(set)
        for data in parsed:
            sources[data["project_code"], data["fiscal_year"]].add(data["source_id"])
        query = Q(pk__in=[])
        for (code, year), identifiers in sources.items():
            query |= Q(project__code=code, fiscal_year=year, source_id__in=identifiers)
        self.transactions = {
            (row.project.code, row.fiscal_year, row.source_id): row
            for row in ReconciliationTransaction.objects.filter(query).select_related("project")
        }
        # Only genuinely new canonical identities use bulk INSERT. Legacy rows
        # found through business_key retain update_or_create's compatibility path.
        keys = [key(data) for data in parsed]
        legacy = dict(
            ReconciliationTransaction.objects.filter(business_key__in=keys).values_list(
                "business_key", "pk"
            )
        )
        codes = {data["project_code"] for data in parsed} - projects.keys()
        batch_projects = {**projects, **Project.objects.in_bulk(codes, field_name="code")}
        new = {}
        for number, payload in zip(self.numbers, self.proposals, strict=True):
            for raw in payload.get("atlas", []):
                row = _parse_new(raw, number)
                code = row.pop("project_code").upper()
                canonical = (code, row["fiscal_year"], row["source_id"])
                business_key = build_business_key(code, row["source_id"], row["fiscal_year"])
                if (
                    canonical in self.transactions
                    or business_key in legacy
                    or code not in batch_projects
                ):
                    continue
                defaults = {k: v for k, v in row.items() if not k.startswith("suggestion_")}
                defaults.update(
                    reference=row["source_id"],
                    label=row["atlas_label"],
                    atlas_status_source=row["bap_status"],
                )
                new.setdefault(
                    canonical,
                    ReconciliationTransaction(
                        project=batch_projects[code], business_key=business_key, **defaults
                    ),
                )
        ReconciliationTransaction.objects.bulk_create(list(new.values()), batch_size=500)
        self.transactions.update(new)
        self.created = {item.pk for item in new.values()}
        self.lines = {
            row.transaction_id: row
            for row in LineReview.objects.filter(
                transaction_id__in=list(
                    dict.fromkeys(
                        [row.pk for row in self.transactions.values()] + list(legacy.values())
                    )
                )
            )
            .select_related("updated_by", "validation_origin")
            .defer("validation_origin__metadata")
        }
        self.previous = (
            {
                row.line_id: row
                for row in CampaignReview.objects.filter(
                    campaign=previous, line_id__in=[row.pk for row in self.lines.values()]
                )
            }
            if previous
            else {}
        )


def publication_records(stream, limit):
    """One look-ahead record; no buffering of the inventory or entire file."""
    from .matrix import check_record

    def records():
        for number, text in enumerate(stream, 2):
            payload = json.loads(text)
            check_record(payload)
            yield number, payload

    rows = records()
    pending = None
    while True:
        row = pending if pending is not None else next(rows, None)
        pending = None
        if row is None:
            return
        if row[1].get("type") != "proposal":
            # Do not retain the last proposal cache while streaming all controls.
            cache, batch = None, None
            yield *row, None
            continue
        batch, size = [row], len(row[1].get("atlas", []))
        while len(batch) < limit and size < limit:
            following = next(rows, None)
            if following is None:
                break
            if following[1].get("type") != "proposal":
                pending = following
                break
            next_size = len(following[1].get("atlas", []))
            if size + next_size > limit:
                pending = following
                break
            batch.append(following)
            size += next_size
        cache = ProposalBatch([payload for _, payload in batch], [number for number, _ in batch])
        for number, payload in batch:
            yield number, payload, cache
