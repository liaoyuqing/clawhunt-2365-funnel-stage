"""AC2: an outdated expected_version returns 409 with the current stage."""
from __future__ import annotations

from sqlalchemy import text

from app.db import get_engine
from tests.conftest import auth, snapshot


def test_stale_version_conflicts_with_current_stage(client, seeder) -> None:
    staff = seeder.staff(role="consultant")
    lead = seeder.lead(stage="visited", version=7, owner=staff)
    seeder.visit(lead, status="completed")
    seeder.commit()
    before = snapshot(lead.id)

    resp = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "quoted", "expected_version": 6},
        headers=auth(staff),
    )

    assert resp.status_code == 409
    body = resp.json()
    assert body["code"] == "LEAD_VERSION_CONFLICT"
    assert body["current_stage"] == "visited"
    assert body["current_version"] == 7
    assert snapshot(lead.id) == before

    with get_engine().connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM sales_stage_logs WHERE lead_id = :id"),
                {"id": str(lead.id)},
            ).scalar_one()
            == 0
        )


def test_second_drag_with_same_version_is_rejected(client, seeder) -> None:
    staff = seeder.staff(role="consultant")
    lead = seeder.lead(stage="contacted", version=1, owner=staff)
    seeder.visit(lead, status="scheduled")
    seeder.commit()

    first = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "visited", "expected_version": 1},
        headers=auth(staff),
    )
    assert first.status_code == 200
    assert first.json()["version"] == 2

    second = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "visited", "expected_version": 1},
        headers=auth(staff),
    )
    assert second.status_code == 409
    assert second.json()["current_stage"] == "visited"
    assert second.json()["current_version"] == 2

    with get_engine().connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM sales_stage_logs WHERE lead_id = :id"),
                {"id": str(lead.id)},
            ).scalar_one()
            == 1
        )
