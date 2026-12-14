"""Freezes the public REST contract.

The UI and the MCP server are written against these routes and fields. This
test generates the OpenAPI schema from the code and compares it to the copy in
`snapshots/openapi.yaml`. If you changed the API on purpose, regenerate it:

    UPDATE_SNAPSHOTS=1 uv run pytest api/tests/test_openapi_snapshot.py

and commit the result, so the reviewer sees the contract change in the diff.
"""
import os
from pathlib import Path

import pytest
from drf_spectacular.generators import SchemaGenerator
from drf_spectacular.renderers import OpenApiYamlRenderer

SNAPSHOT = Path(__file__).parent / "snapshots" / "openapi.yaml"


def current_schema() -> str:
    schema = SchemaGenerator().get_schema(request=None, public=True)
    return OpenApiYamlRenderer().render(schema, renderer_context={}).decode()


@pytest.mark.django_db
def test_api_contract_matches_the_snapshot():
    schema = current_schema()

    if os.environ.get("UPDATE_SNAPSHOTS"):
        SNAPSHOT.parent.mkdir(exist_ok=True)
        SNAPSHOT.write_text(schema)

    assert SNAPSHOT.exists(), "No snapshot yet. Run once with UPDATE_SNAPSHOTS=1."
    assert schema == SNAPSHOT.read_text(), (
        "The API contract changed. If that is intended, regenerate the snapshot "
        "with UPDATE_SNAPSHOTS=1 and commit it."
    )
