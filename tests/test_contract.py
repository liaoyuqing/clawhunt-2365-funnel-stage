"""Contract tests: guards, validation, data scope, OpenAPI and the migration itself."""
from __future__ import annotations

from sqlalchemy import text

from app.db import get_engine
from tests.conftest import ORG_ID, SITE_A, SITE_B, OTHER_ORG, auth

REASON = "客户预算恢复，同意下周重新安排参观"


def test_missing_actor_header_is_401(client, seeder) -> None:
    staff = seeder.staff()
    lead = seeder.lead(stage="new", owner=staff)
    seeder.commit()

    resp = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "contacted", "expected_version": 1},
    )
    assert resp.status_code == 401
    assert resp.json()["code"] == "UNAUTHENTICATED"


def test_unknown_target_stage_is_422(client, seeder) -> None:
    staff = seeder.staff()
    lead = seeder.lead(stage="new", owner=staff)
    seeder.commit()

    resp = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "unicorn", "expected_version": 1},
        headers=auth(staff),
    )
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == "REQUEST_VALIDATION_FAILED"
    assert body["missing"][0]["code"] == "INVALID_FIELD"
    assert body["missing"][0]["message"].startswith("字段 target_stage")


def test_signed_is_system_only(client, seeder) -> None:
    staff = seeder.staff(role="club_manager")
    lead = seeder.lead(stage="contracted", version=2, owner=staff)
    seeder.commit()

    resp = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "signed", "expected_version": 2},
        headers=auth(staff),
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "STAGE_SIGNED_SYSTEM_ONLY"


def test_public_pool_lead_cannot_move(client, seeder) -> None:
    staff = seeder.staff()
    lead = seeder.lead(stage="new", pool_state="public", owner=None)
    seeder.commit()

    resp = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "contacted", "expected_version": 1},
        headers=auth(staff),
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "LEAD_IN_PUBLIC_POOL"


def test_lead_outside_data_scope_is_404(client, seeder) -> None:
    staff = seeder.staff(sites=[SITE_A])
    other_site_lead = seeder.lead(stage="new", site_id=SITE_B)
    other_org_lead = seeder.lead(stage="new", org_id=OTHER_ORG)
    seeder.commit()

    for lead in (other_site_lead, other_org_lead):
        resp = client.post(
            f"/api/sales/leads/{lead.id}/stage",
            json={"target_stage": "contacted", "expected_version": 1},
            headers=auth(staff),
        )
        assert resp.status_code == 404
        assert resp.json()["code"] == "LEAD_NOT_FOUND"


def test_org_scope_staff_sees_all_sites(client, seeder) -> None:
    staff = seeder.staff(data_scope="org", sites=[SITE_A])
    lead = seeder.lead(stage="new", site_id=SITE_B)
    seeder.commit()

    resp = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "contacted", "expected_version": 1},
        headers=auth(staff),
    )
    assert resp.status_code == 200
    assert resp.json()["stage"] == "contacted"


def test_backward_move_requires_ten_character_reason(client, seeder) -> None:
    staff = seeder.staff()
    lead = seeder.lead(stage="visited", version=2, owner=staff)
    seeder.visit(lead, status="completed")
    seeder.commit()

    short = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "contacted", "reason": "客户改期", "expected_version": 2},
        headers=auth(staff),
    )
    assert short.status_code == 422
    assert short.json()["code"] == "REASON_INVALID"
    assert short.json()["missing"] == [
        {"code": "REASON_TOO_SHORT", "message": "后退或标记流失时需填写不少于 10 个字的原因"}
    ]

    ok = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "contacted", "reason": REASON, "expected_version": 2},
        headers=auth(staff),
    )
    assert ok.status_code == 200
    assert ok.json()["stage"] == "contacted"


def test_lost_requires_reason_code(client, seeder) -> None:
    staff = seeder.staff()
    lead = seeder.lead(stage="negotiating", version=4, owner=staff)
    seeder.commit()

    missing_code = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={"target_stage": "lost", "reason": REASON, "expected_version": 4},
        headers=auth(staff),
    )
    assert missing_code.status_code == 422
    assert missing_code.json()["code"] == "LOST_REASON_CODE_INVALID"
    assert missing_code.json()["missing"] == [
        {"code": "LOST_REASON_CODE_REQUIRED", "message": "标记流失时必须选择流失原因"}
    ]

    ok = client.post(
        f"/api/sales/leads/{lead.id}/stage",
        json={
            "target_stage": "lost",
            "reason": REASON,
            "lost_reason_code": "PRICE",
            "expected_version": 4,
        },
        headers=auth(staff),
    )
    assert ok.status_code == 200
    with get_engine().connect() as conn:
        row = conn.execute(
            text("SELECT stage, version, lost_reason_code FROM sales_leads WHERE id = :id"),
            {"id": str(lead.id)},
        ).one()
    assert tuple(row) == ("lost", 5, "PRICE")


def test_stage_check_on_public_pool_hints_without_writing(client, seeder) -> None:
    staff = seeder.staff()
    lead = seeder.lead(stage="new", pool_state="public")
    seeder.commit()

    resp = client.get(
        f"/api/sales/leads/{lead.id}/stage-check",
        params={"target": "contacted"},
        headers=auth(staff),
    )
    assert resp.status_code == 200
    assert resp.json()["allowed"] is False
    assert resp.json()["code"] == "LEAD_IN_PUBLIC_POOL"


def test_openapi_describes_both_endpoints(client) -> None:
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]
    assert "/api/sales/leads/{lead_id}/stage" in paths
    assert "/api/sales/leads/{lead_id}/stage-check" in paths
    post_body = paths["/api/sales/leads/{lead_id}/stage"]["post"]["requestBody"]
    ref = post_body["content"]["application/json"]["schema"]["$ref"]
    model = schema["components"]["schemas"][ref.rsplit("/", 1)[-1]]
    assert set(model["required"]) == {"target_stage", "expected_version"}
    assert "lost_reason_code" in model["properties"]
    check_params = paths["/api/sales/leads/{lead_id}/stage-check"]["get"]["parameters"]
    target_param = [item for item in check_params if item["name"] == "target"][0]
    assert target_param["required"] is True
    param_schema = target_param["schema"]
    if "$ref" in param_schema:
        param_schema = schema["components"]["schemas"][param_schema["$ref"].rsplit("/", 1)[-1]]
    assert set(param_schema["enum"]) == {
        "new",
        "contacted",
        "visited",
        "quoted",
        "negotiating",
        "contracted",
        "lost",
        "signed",
    }


def test_alembic_head_and_version_column(client) -> None:
    with get_engine().connect() as conn:
        head = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        column = conn.execute(
            text(
                "SELECT data_type, is_nullable FROM information_schema.columns "
                "WHERE table_name = 'sales_leads' AND column_name = 'version'"
            )
        ).one()
    assert head == "0002_lead_stage"
    assert tuple(column) == ("integer", "NO")