"""Give the toolbox service account access to the tables its tools use.

`audit_ledger` is left out on purpose: no tool reads it.
"""

from __future__ import annotations

import argparse
import re

from google.cloud import bigquery

DATASET_ID = "harden_retail"
TABLE_ROLES = {
    "sales": "roles/bigquery.dataViewer",
    "customers": "roles/bigquery.dataViewer",
    # log_support_note inserts rows. BigQuery has no insert-only role.
    "support_notes": "roles/bigquery.dataEditor",
}


def grant_statements(member: str) -> list[str]:
    if not re.fullmatch(r"serviceAccount:[a-z0-9-]+@[a-z0-9.:-]+", member):
        raise ValueError(f"Not a service account member: {member!r}")
    return [
        f'GRANT `{role}` ON TABLE {DATASET_ID}.{table} TO "{member}"'
        for table, role in TABLE_ROLES.items()
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--location", required=True)
    parser.add_argument("--member", required=True)
    args = parser.parse_args()
    client = bigquery.Client(project=args.project, location=args.location)
    for statement in grant_statements(args.member):
        client.query_and_wait(statement)
        print(f"  {statement}")


if __name__ == "__main__":
    main()
