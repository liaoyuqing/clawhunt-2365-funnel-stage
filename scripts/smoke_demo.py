"""Seed fictional data and drive both endpoints, printing real request/response pairs.

Run: python scripts/smoke_demo.py
Every value below is invented; no real person or company is involved.
"""
from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db import get_engine, get_session_factory
from app.main import app
from app.models import SalesLead, SalesQuote, SalesStaff, SalesVisit

ORG = uuid.UUID("11111111-1111-4111-8111-111111111111")
SITE_A = uuid.UUID("22222222-2222-4222-8222-222222222222")
SITE_B = uuid.UUID("33333333-3333-4333-8333-333333333333")
CONSULTANT = uuid.UUID("44444444-4444-4444-8444-444444444444")
SUPERVISOR = uuid.UUID("55555555-5555-4555-8555-555555555555")
LEAD_VISITED = uuid.UUID("66666666-6666-4666-8666-666666666666")
LEAD_STUCK = uuid.UUID("77777777-7777-4777-8777-777777777777")
LEAD_LOST = uuid.UUID("88888888-8888-4888-8888-888888888888")
LEAD_PUBLIC = uuid.UUID("99999999-9999-4999-8999-999999999999")


def reset() -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "TRUNCATE sales_stage_logs, sales_contracts, sales_quotes, sales_visits, "
                "sales_leads, sales_staff RESTART IDENTITY CASCADE"
            )
        )


def seed() -> None:
    session = get_session_factory()()
    try:
        session.add_all(
            [
                SalesStaff(
                    id=CONSULTANT,
                    org_id=ORG,
                    site_id=SITE_A,
                    display_name="虚构业务员甲",
                    role="consultant",
                    data_scope="site",
                    scope_site_ids=[str(SITE_A)],
                ),
                SalesStaff(
                    id=SUPERVISOR,
                    org_id=ORG,
                    site_id=SITE_A,
                    display_name="虚构招商主管乙",
                    role="supervisor",
                    data_scope="site",
                    scope_site_ids=[str(SITE_A)],
                ),
            ]
        )
        session.flush()
        session.add_all(
            [
                SalesLead(
                    id=LEAD_VISITED,
                    org_id=ORG,
                    site_id=SITE_A,
                    name="虚构联系人A",
                    company_name="某虚构会员企业A",
                    stage="contacted",
                    version=1,
                    owner_staff_id=CONSULTANT,
                ),
                SalesLead(
                    id=LEAD_STUCK,
                    org_id=ORG,
                    site_id=SITE_A,
                    name="虚构联系人B",
                    company_name="某虚构会员企业B",
                    stage="contacted",
                    version=1,
                    owner_staff_id=CONSULTANT,
                ),
                SalesLead(
                    id=LEAD_LOST,
                    org_id=ORG,
                    site_id=SITE_A,
                    name="虚构联系人C",
                    company_name="某虚构会员企业C",
                    stage="lost",
                    version=3,
                    lost_reason_code="PRICE",
                    owner_staff_id=CONSULTANT,
                ),
                SalesLead(
                    id=LEAD_PUBLIC,
                    org_id=ORG,
                    site_id=SITE_A,
                    name="虚构联系人D",
                    company_name="某虚构会员企业D",
                    stage="new",
                    version=1,
                    pool_state="public",
                ),
            ]
        )
        session.flush()
        session.add(SalesVisit(id=uuid.uuid4(), lead_id=LEAD_VISITED, status="scheduled"))
        session.add(
            SalesQuote(
                id=uuid.uuid4(),
                lead_id=LEAD_STUCK,
                status="draft",
                amount_cents=880000,
            )
        )
        session.commit()
    finally:
        session.close()


OUT = Path(__file__).resolve().parents[1] / "docs" / "checks" / "smoke.log"
LINES: list[str] = []


def emit(text: str) -> None:
    LINES.append(text)
    print(text)


def show(label: str, status: int, payload: dict) -> None:
    emit("")
    emit("### " + label)
    emit("HTTP " + str(status))
    emit(json.dumps(payload, ensure_ascii=False, indent=2))


def main() -> None:
    reset()
    seed()
    client = TestClient(app)
    consultant = {"X-Actor-Id": str(CONSULTANT)}
    supervisor = {"X-Actor-Id": str(SUPERVISOR)}

    resp = client.get("/healthz")
    show("GET /healthz", resp.status_code, resp.json())

    resp = client.get(
        "/api/sales/leads/" + str(LEAD_VISITED) + "/stage-check",
        params={"target": "visited"},
        headers=consultant,
    )
    show("GET stage-check target=visited (visit exists)", resp.status_code, resp.json())

    resp = client.get(
        "/api/sales/leads/" + str(LEAD_STUCK) + "/stage-check",
        params={"target": "quoted"},
        headers=consultant,
    )
    show("GET stage-check target=quoted (no approved quote)", resp.status_code, resp.json())

    resp = client.post(
        "/api/sales/leads/" + str(LEAD_STUCK) + "/stage",
        json={"target_stage": "visited", "expected_version": 1},
        headers=consultant,
    )
    show("POST stage target=visited without a visit", resp.status_code, resp.json())

    resp = client.post(
        "/api/sales/leads/" + str(LEAD_VISITED) + "/stage",
        json={"target_stage": "visited", "expected_version": 1},
        headers=consultant,
    )
    show("POST stage target=visited with a visit", resp.status_code, resp.json())

    resp = client.post(
        "/api/sales/leads/" + str(LEAD_VISITED) + "/stage",
        json={"target_stage": "quoted", "expected_version": 1},
        headers=consultant,
    )
    show("POST stage again with the stale version 1", resp.status_code, resp.json())

    resp = client.post(
        "/api/sales/leads/" + str(LEAD_VISITED) + "/stage",
        json={"target_stage": "signed", "expected_version": 2},
        headers=consultant,
    )
    show("POST stage target=signed", resp.status_code, resp.json())

    resp = client.post(
        "/api/sales/leads/" + str(LEAD_LOST) + "/stage",
        json={
            "target_stage": "new",
            "reason": "客户预算恢复，同意下周重新安排参观",
            "expected_version": 3,
        },
        headers=consultant,
    )
    show("POST stage lost->new as consultant", resp.status_code, resp.json())

    resp = client.post(
        "/api/sales/leads/" + str(LEAD_LOST) + "/stage",
        json={
            "target_stage": "new",
            "reason": "客户预算恢复，同意下周重新安排参观",
            "expected_version": 3,
        },
        headers=supervisor,
    )
    show("POST stage lost->new as supervisor", resp.status_code, resp.json())

    resp = client.post(
        "/api/sales/leads/" + str(LEAD_PUBLIC) + "/stage",
        json={"target_stage": "contacted", "expected_version": 1},
        headers=consultant,
    )
    show("POST stage on a public-pool lead", resp.status_code, resp.json())

    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT from_stage, to_stage, trigger, version_before, version_after "
                "FROM sales_stage_logs ORDER BY created_at"
            )
        ).all()
    emit("")
    emit("### sales_stage_logs written by this run")
    for row in rows:
        emit(" | ".join(str(item) for item in row))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(LINES) + "\n", encoding="utf-8")
    print("")
    print("log written to " + str(OUT.relative_to(OUT.parents[1])))


if __name__ == "__main__":
    main()