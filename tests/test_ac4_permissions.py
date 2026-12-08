"""AC4: only a supervisor or a club manager may reactivate a lost lead."""
from __future__ import annotations

from sqlalchemy import text

from app.db import get_engine
from tests.conftest import auth

REASON = "客户预算恢复，同意下周重新安排参观"


def test_consultant_cannot_reactivate_lost_lead(client, seeder) -> None:
    staff = seeder.staff(role="consultant")
    lead = seeder.lead(stage="lost", version=5, owner=staff)
    seeder.commit()

    resp = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "new", "reason": REASON, "expected_version": 5},
        headers=auth(staff),
    )

    assert resp.status_code == 403
    body = resp.json()
    assert body["code"] == "STAGE_REACTIVATION_FORBIDDEN"
    assert "主管" in body["message"]

    with get_engine().connect() as conn:
        row = conn.execute(
            text("SELECT stage, version FROM sales_leads WHERE id = :id"),
            {"id": str(lead.id)},
        ).one()
        assert tuple(row) == ("lost", 5)
        assert (
            conn.execute(
                text("SELECT count(*) FROM sales_stage_logs WHERE lead_id = :id"),
                {"id": str(lead.id)},
            ).scalar_one()
            == 0
        )


def test_supervisor_can_reactivate_lost_lead(client, seeder) -> None:
    staff = seeder.staff(role="supervisor")
    lead = seeder.lead(stage="lost", version=5, owner=staff)
    seeder.commit()

    resp = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "new", "reason": REASON, "expected_version": 5},
        headers=auth(staff),
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["from_stage"] == "lost"
    assert body["stage"] == "new"
    assert body["version"] == 6


def test_club_manager_can_reactivate_lost_lead(client, seeder) -> None:
    staff = seeder.staff(role="club_manager")
    lead = seeder.lead(stage="lost", version=2, owner=staff)
    seeder.commit()

    resp = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "new", "reason": REASON, "expected_version": 2},
        headers=auth(staff),
    )

    assert resp.status_code == 200
    assert resp.json()["stage"] == "new"


def test_lost_lead_can_only_go_back_to_new(client, seeder) -> None:
    staff = seeder.staff(role="supervisor")
    lead = seeder.lead(stage="lost", version=3, owner=staff)
    seeder.commit()

    resp = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "contacted", "reason": REASON, "expected_version": 3},
        headers=auth(staff),
    )

    assert resp.status_code == 422
    assert resp.json()["code"] == "STAGE_FROM_LOST_INVALID"
