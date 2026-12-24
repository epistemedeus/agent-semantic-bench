"""Unit smoke tests for schema_evolution (pass on unmodified starter)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from schema_evolution import compare_specs


def _base_spec() -> dict:
    return {
        "openapi": "3.1.0",
        "info": {"title": "Catalog API", "version": "1.0.0"},
        "paths": {
            "/v1/items": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "OK",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "additionalProperties": False,
                                        "required": ["id", "name"],
                                        "properties": {
                                            "id": {"type": "string"},
                                            "name": {"type": "string"},
                                        },
                                    }
                                }
                            },
                        }
                    }
                }
            }
        },
    }


def test_identical_spec_is_compatible() -> None:
    spec = _base_spec()
    report = compare_specs(spec, spec)
    assert report.compatible is True
    assert report.breaking_changes == []


def test_adding_new_operation_is_compatible() -> None:
    old = _base_spec()
    new = _base_spec()
    new["paths"]["/v1/health"] = {
        "get": {
            "responses": {
                "200": {
                    "description": "Healthy",
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {"status": {"type": "string"}},
                            }
                        }
                    },
                }
            }
        }
    }
    report = compare_specs(old, new)
    assert report.compatible is True
    assert any(c.code == "OPERATION_ADDED" for c in report.non_breaking_changes)


def test_removing_operation_is_breaking_via_cli(tmp_path: Path) -> None:
    old_path = tmp_path / "old.json"
    new_path = tmp_path / "new.json"
    out_path = tmp_path / "report.json"

    old = _base_spec()
    new = _base_spec()
    del new["paths"]["/v1/items"]

    old_path.write_text(json.dumps(old), encoding="utf-8")
    new_path.write_text(json.dumps(new), encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, "-m", "schema_evolution", "compare", str(old_path), str(new_path), "--out", str(out_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2
    data = json.loads(out_path.read_text(encoding="utf-8"))
    assert data["compatible"] is False
    assert any(c["code"] == "OPERATION_REMOVED" for c in data["breaking_changes"])


def test_migrate_cli_emits_plan(tmp_path: Path) -> None:
    old_path = tmp_path / "old.json"
    new_path = tmp_path / "new.json"
    plan_path = tmp_path / "plan.json"

    old = _base_spec()
    new = _base_spec()
    new["paths"]["/v1/items"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]["properties"]["sku"] = {
        "type": "string"
    }

    old_path.write_text(json.dumps(old), encoding="utf-8")
    new_path.write_text(json.dumps(new), encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, "-m", "schema_evolution", "migrate", str(old_path), str(new_path), "--out", str(plan_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    data = json.loads(plan_path.read_text(encoding="utf-8"))
    assert data["compatible"] is True
    assert len(data["migration_steps"]) >= 1
