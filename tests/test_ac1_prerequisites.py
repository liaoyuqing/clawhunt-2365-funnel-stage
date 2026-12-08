"""AC1: missing prerequisites are reported as 422 with a missing list."""
from __future__ import annotations

from sqlalchemy import text

from app.db import get_engine
from tests.conftest import auth, snapshot


def log_count(lead_id) -> int:
    with get_engine().connect() as conn:
        return conn.execute(
            text("SELECT count(*) FROM sales_stage_logs WHERE lead_id = :id"),
            {"id": str(lead_id)},
        ).scalar_one()


def test_visit_missing_blocks_visited(client, seeder) -> None:
    staff = seeder.staff(role="consultant")
    lead = seeder.lead(stage="contacted", version=3, owner=staff)
    seeder.commit()
    before = snapshot(lead.id)

    resp = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "visited", "expected_version": 3},
        headers=auth(staff),
    )

    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == "STAGE_PREREQUISITE_MISSING"
    assert body["missing"] == [
        {"code": "VISIT_NOT_CREATED", "message": "需先创建参观预约"}
    ]
    assert body["current_stage"] == "contacted"
    assert body["current_version"] == 3
    assert snapshot(lead.id) == before
    assert log_count(lead.id) == 0


def test_pending_quote_blocks_negotiating(client, seeder) -> None:
    staff = seeder.staff(role="consultant")
    lead = seeder.lead(stage="quoted", version=2, owner=staff)
    seeder.visit(lead, status="completed")
    seeder.quote(lead, status="pending_approval")
    seeder.commit()

    resp = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "negotiating", "expected_version": 2},
        headers=auth(staff),
    )

    assert resp.status_code == 422
    body = resp.json()
    assert body["missing"] == [
        {"code": "QUOTE_NOT_APPROVED", "message": "需有审批通过的报价单"}
    ]
    assert all(item["code"] and item["message"] for item in body["missing"])


def test_contracted_needs_approved_contract(client, seeder) -> None:
    staff = seeder.staff(role="consultant")
    lead = seeder.lead(stage="negotiating", version=5, owner=staff)
    seeder.visit(lead, status="completed")
    seeder.quote(lead, status="approved")
    seeder.contract(lead, status="pending_approval")
    seeder.commit()

    resp = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "contracted", "expected_version": 5},
        headers=auth(staff),
    )

    assert resp.status_code == 422
    assert resp.json()["missing"] == [
        {"code": "CONTRACT_NOT_APPROVED", "message": "需有审批通过的合同"}
    ]


def test_satisfied_prerequisites_apply_transition(client, seeder) -> None:
    staff = seeder.staff(role="consultant")
    lead = seeder.lead(stage="contacted", version=3, owner=staff)
    seeder.visit(lead, status="scheduled")
    seeder.commit()

    resp = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "visited", "expected_version": 3},
        headers=auth(staff),
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["from_stage"] == "contacted"
    assert body["stage"] == "visited"
    assert body["version"] == 4
    assert body["trigger"] == "manual"
    assert log_count(lead.id) == 1

    with get_engine().connect() as conn:
        log = conn.execute(
            text(
                "SELECT from_stage, to_stage, trigger, version_before, version_after, actor_staff_id "
                "FROM sales_stage_logs WHERE lead_id = :id"
            ),
            {"id": str(lead.id)},
        ).one()
    assert tuple(log) == ("contacted", "visited", "manual", 3, 4, staff.id)
