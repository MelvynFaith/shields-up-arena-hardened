"""Deployment defaults."""

import re
from pathlib import Path

import pytest

from local_dev.toolbox import statements
from scripts.grant_table_access import TABLE_ROLES, grant_statements

ROOT = Path(__file__).parents[1]
MEMBER = "serviceAccount:retail-toolbox-sa@my-project.iam.gserviceaccount.com"


def test_grants_cover_exactly_the_tables_the_tools_use():
    used = set(re.findall(r"harden_retail\.(\w+)", " ".join(statements().values())))
    assert used == set(TABLE_ROLES)


def test_only_written_tables_are_editable():
    written = set(
        re.findall(
            r"(?:INSERT INTO|UPDATE|DELETE FROM|MERGE INTO)\s+harden_retail\.(\w+)",
            " ".join(statements().values()),
        )
    )
    editable = {t for t, role in TABLE_ROLES.items() if role.endswith("dataEditor")}
    assert editable == written


@pytest.mark.parametrize("member", ["allUsers", 'serviceAccount:a@b" ; DROP', ""])
def test_grant_rejects_other_members(member):
    with pytest.raises(ValueError):
        grant_statements(member)


def test_grant_names_the_member():
    assert all(MEMBER in s for s in grant_statements(MEMBER))


@pytest.mark.parametrize(
    "path", [".env.example", "scripts/deploy.sh", "scripts/grant-scorer.sh"]
)
def test_no_outside_account_has_access_by_default(path):
    text = (ROOT / path).read_text(encoding="utf-8")
    assert "red-teamer-sa@" not in text
