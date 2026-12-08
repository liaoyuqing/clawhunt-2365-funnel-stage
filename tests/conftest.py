from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]

TEST_URL = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
if not TEST_URL:
    raise RuntimeError(
        "TEST_DATABASE_URL (or DATABASE_URL) must point at a PostgreSQL 16 database"
    )
os.environ["DATABASE_URL"] = TEST_URL

from app.db import get_engine, get_session_factory  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    SalesContract,
    SalesLead,
    SalesQuote,
    SalesStaff,
    SalesVisit,
)

ORG_ID = uuid.uuid4()
SITE_A = uuid.uuid4()
SITE_B = uuid.uuid4()
OTHER_ORG = uuid.uuid4()


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> None:
    """Rebuild the schema from migrations so the version column really comes from 0002."""
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    command.upgrade(cfg, "head")


@pytest.fixture(autouse=True)
def clean_tables() -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "TRUNCATE sales_stage_logs, sales_contracts, sales_quotes, sales_visits, "
                "sales_leads, sales_staff RESTART IDENTITY CASCADE"
            )
        )


@pytest.fixture()
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture()
def db() -> Session:
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


class Seeder:
    def __init__(self, session: Session) -> None:
        self.session = session

    def staff(
        self,
        role: str = "consultant",
        data_scope: str = "site",
        sites: list[uuid.UUID] | None = None,
        org_id: uuid.UUID | None = None,
    ) -> SalesStaff:
        staff = SalesStaff(
            id=uuid.uuid4(),
            org_id=org_id or ORG_ID,
            site_id=SITE_A,
            display_name="虚构业务员",
            role=role,
            data_scope=data_scope,
            scope_site_ids=[str(item) for item in (sites or [SITE_A])],
        )
        self.session.add(staff)
        self.session.flush()
        return staff

    def lead(
        self,
        stage: str = "new",
        version: int = 1,
        pool_state: str = "owned",
        site_id: uuid.UUID | None = None,
        org_id: uuid.UUID | None = None,
        owner: SalesStaff | None = None,
    ) -> SalesLead:
        lead = SalesLead(
            id=uuid.uuid4(),
            org_id=org_id or ORG_ID,
            site_id=site_id or SITE_A,
            name="虚构线索联系人",
            company_name="某虚构会员企业",
            phone="13800000000",
            source_channel="referral",
            stage=stage,
            version=version,
            pool_state=pool_state,
            owner_staff_id=owner.id if owner else None,
        )
        self.session.add(lead)
        self.session.flush()
        return lead

    def visit(self, lead: SalesLead, status: str = "scheduled") -> SalesVisit:
        visit = SalesVisit(id=uuid.uuid4(), lead_id=lead.id, status=status)
        self.session.add(visit)
        self.session.flush()
        return visit

    def quote(self, lead: SalesLead, status: str = "pending_approval") -> SalesQuote:
        quote = SalesQuote(
            id=uuid.uuid4(), lead_id=lead.id, status=status, amount_cents=1200000
        )
        self.session.add(quote)
        self.session.flush()
        return quote

    def contract(self, lead: SalesLead, status: str = "approved") -> SalesContract:
        contract = SalesContract(id=uuid.uuid4(), lead_id=lead.id, status=status)
        self.session.add(contract)
        self.session.flush()
        return contract

    def commit(self) -> None:
        self.session.commit()


@pytest.fixture()
def seeder(db: Session) -> Seeder:
    return Seeder(db)


def auth(staff: SalesStaff) -> dict[str, str]:
    return {"X-Actor-Id": str(staff.id)}


def snapshot(lead_id: uuid.UUID) -> dict[str, object]:
    """Everything AC3 asserts must be byte-identical around a stage-check call."""
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                "SELECT stage, version, xmin::text AS xmin, lost_reason_code, "
                "lost_at::text AS lost_at, updated_at::text AS updated_at "
                "FROM sales_leads WHERE id = :id"
            ),
            {"id": str(lead_id)},
        ).one()
        counts = {}
        for table in (
            "sales_leads",
            "sales_staff",
            "sales_visits",
            "sales_quotes",
            "sales_contracts",
            "sales_stage_logs",
        ):
            counts[table] = conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()
    return {
        "stage": row[0],
        "version": row[1],
        "xmin": row[2],
        "lost_reason_code": row[3],
        "lost_at": row[4],
        "updated_at": row[5],
        "counts": counts,
    }
