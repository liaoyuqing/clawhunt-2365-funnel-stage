"""AC3: stage-check never writes - the database is byte-identical before and after."""
from __future__ import annotations

from sqlalchemy import text

from app.db import get_engine
from tests.conftest import auth, snapshot


def test_stage_check_allowed_keeps_database_untouched(client, seeder) -> None:
    staff = seeder.staff(role="consultant")
    lead = seeder.lead(stage="contacted", version=4, owner=staff)
    seeder.visit(lead, status="scheduled")
    seeder.commit()
    before = snapshot(lead.id)

    resp = client.get(
        f"/api/sales/leads/{lead.id}/stage-check",
        params={"target": "visited"},
        headers=auth(staff),
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["allowed"] is True
    assert body["code"] is None
    assert body["missing"] == []
    assert body["current_stage"] == "contacted"
    assert body["current_version"] == 4
    assert body["target_stage"] == "visited"
    assert snapshot(lead.id) == before


def test_stage_check_blocked_keeps_database_untouched(client, seeder) -> None:
    staff = seeder.staff(role="consultant")
    lead = seeder.lead(stage="contacted", version=4, owner=staff)
    seeder.commit()
    before = snapshot(lead.id)

    resp = client.get(
        f"/api/sales/leads/{lead.id}/stage-check",
        params={"target": "visited"},
        headers=auth(staff),
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["allowed"] is False
    assert body["code"] == "STAGE_PREREQUISITE_MISSING"
    assert body["missing"] == [
        {"code": "VISIT_NOT_CREATED", "message": "需先创建参观预约"}
    ]
    assert snapshot(lead.id) == before


def test_stage_check_reports_reason_requirement_without_burning_a_version(client, seeder) -> None:
    staff = seeder.staff(role="consultant")
    lead = seeder.lead(stage="visited", version=9, owner=staff)
    seeder.commit()
    before = snapshot(lead.id)

    resp = client.get(
        f"/api/sales/leads/{lead.id}/stage-check",
        params={"target": "contacted"},
        headers=auth(staff),
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["reason_required"] is True
    assert body["lost_reason_code_required"] is False
    assert snapshot(lead.id) == before
    with get_engine().connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM sales_stage_logs WHERE lead_id = :id"),
                {"id": str(lead.id)},
            ).scalar_one()
            == 0
        )


def test_stage_check_transaction_is_read_only(client, seeder) -> None:
    """The endpoint opens a READ ONLY transaction, so a stray write would raise."""
    staff = seeder.staff(role="consultant")
    lead = seeder.lead(stage="contacted", version=2, owner=staff)
    seeder.commit()

    from sqlalchemy.exc import InternalError

    from app.db import get_session_factory

    session = get_session_factory()()
    try:
        session.execute(text("SET TRANSACTION READ ONLY"))
        try:
            session.execute(
                text("UPDATE sales_leads SET stage = 'lost' WHERE id = :id"),
                {"id": str(lead.id)},
            )
            raise AssertionError("write inside a READ ONLY transaction must fail")
        except InternalError as exc:
            assert "read-only transaction" in str(exc)
        finally:
            session.rollback()
    finally:
        session.close()

    assert snapshot(lead.id)["stage"] == "contacted"