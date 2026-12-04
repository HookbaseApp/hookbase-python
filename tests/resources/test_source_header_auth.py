"""Source header auth (API migration 0154): verificationMethod and verificationHeader on create,
update, import and every source response.

A header-auth source checks its signing secret as a static credential (a bearer token, a Basic
pair or a custom header's value) instead of the provider's signature. The credential is still the
signing secret, so it stays out of repr() and validation errors exactly as before.
"""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError as PydanticValidationError

from hookbase import ValidationError
from hookbase.errors import HookbaseError
from hookbase.models import (
    CreateSourceParams,
    Source,
    SourceWithSecret,
    UpdateSourceParams,
)
from hookbase.models.sources import CLEARABLE_SOURCE_FIELDS, update_source_body

from ..conftest import make_paginated_response, sent_body

CREDENTIAL = "hb-test-Token_9x7Qw2Lm5Zr8Kp3V"

SOURCE = {
    "id": "src_1", "organizationId": "org_1", "name": "ERP", "slug": "erp", "provider": None,
    "catalogProvider": None, "description": None, "verificationMethod": "header",
    "verificationHeader": "x-webhook-token", "hasSigningSecret": True,
    "signingSecretLast4": "...3V", "awaitingSigningSecret": False,
    "verifiesWithoutSecret": False, "rejectInvalidSignatures": True, "isActive": True,
}
BEARER = {**SOURCE, "id": "src_2", "slug": "zap", "verificationMethod": "bearer",
          "verificationHeader": None}


def test_verification_fields_read_back_on_get_list_and_create(mock_api, client):
    mock_api.get("/api/sources/src_1").respond(200, json={"source": SOURCE})
    mock_api.get("/api/sources").respond(200, json=make_paginated_response(
        [SOURCE, BEARER], data_key="sources"))
    mock_api.post("/api/sources").respond(201, json={"source": {
        **SOURCE, "signingSecret": CREDENTIAL}})

    got = client.sources.get("src_1")
    assert (got.verification_method, got.verification_header) == ("header", "x-webhook-token")
    listed = client.sources.list().data
    assert [(s.verification_method, s.verification_header) for s in listed] == [
        ("header", "x-webhook-token"), ("bearer", None)]
    created = client.sources.create({"name": "ERP", "slug": "erp",
                                     "verificationMethod": "header",
                                     "verificationHeader": "X-Webhook-Token"})
    assert created.verification_method == "header"
    # The credential is the signing secret: returned once, and never in repr() or str().
    assert created.signing_secret == CREDENTIAL
    assert CREDENTIAL not in repr(created) and CREDENTIAL not in str(created)


def test_source_without_verification_fields_reads_as_signature():
    """An API from before 0154 sends neither field: the provider's signature, no header."""
    bare = {k: v for k, v in SOURCE.items()
            if k not in ("verificationMethod", "verificationHeader")}
    src = Source.model_validate(bare)
    assert (src.verification_method, src.verification_header) == ("signature", None)


def test_unknown_verification_method_round_trips():
    src = Source.model_validate({**SOURCE, "verificationMethod": "mtls"})
    assert src.verification_method == "mtls"
    assert json.loads(src.model_dump_json(by_alias=True))["verificationMethod"] == "mtls"
    params = CreateSourceParams(name="X", slug="x", verification_method="mtls")
    assert params.model_dump(by_alias=True, exclude_none=True)["verificationMethod"] == "mtls"


def test_create_sends_the_verification_fields_only_when_set(mock_api, client):
    route = mock_api.post("/api/sources").respond(201, json={"source": SOURCE})

    client.sources.create(CreateSourceParams(
        name="ERP", slug="erp", verification_method="header",
        verification_header="X-Webhook-Token", signing_secret=CREDENTIAL))
    assert sent_body(route) == {
        "name": "ERP", "slug": "erp", "verificationMethod": "header",
        "verificationHeader": "X-Webhook-Token", "signingSecret": CREDENTIAL}

    client.sources.create(CreateSourceParams(name="ERP", slug="erp", provider="github"))
    body = sent_body(route)
    assert "verificationMethod" not in body and "verificationHeader" not in body


def test_update_to_bearer_sends_only_the_method(mock_api, client):
    """Switching away from "header" clears the header on the API's side: no null is needed."""
    route = mock_api.patch("/api/sources/src_1").respond(200, json={"success": True})
    client.sources.update("src_1", UpdateSourceParams(verification_method="bearer"))
    assert sent_body(route) == {"verificationMethod": "bearer"}

    client.sources.update("src_1", UpdateSourceParams(name="Renamed"))
    assert sent_body(route) == {"name": "Renamed"}


def test_update_sets_a_new_header(mock_api, client):
    route = mock_api.patch("/api/sources/src_1").respond(200, json={"success": True})
    client.sources.update("src_1", UpdateSourceParams(verification_header="X-Other-Token"))
    assert sent_body(route) == {"verificationHeader": "X-Other-Token"}


@pytest.mark.parametrize("name", ["verificationHeader", "verification_header"])
def test_clear_sends_a_null_verification_header(name):
    assert "verificationHeader" in CLEARABLE_SOURCE_FIELDS
    assert update_source_body(UpdateSourceParams(clear=[name])) == {"verificationHeader": None}
    assert update_source_body({"clear": [name]}) == {"verificationHeader": None}


def test_clear_and_set_verification_header_is_refused():
    with pytest.raises(HookbaseError, match="also set"):
        update_source_body(UpdateSourceParams(verification_header="X-T",
                                              clear=["verificationHeader"]))


def test_verification_method_cannot_be_cleared():
    """The API takes no null for it: switch to "signature" instead."""
    assert "verificationMethod" not in CLEARABLE_SOURCE_FIELDS
    with pytest.raises(HookbaseError, match="not one of"):
        update_source_body({"clear": ["verificationMethod"]})


def test_import_passes_the_verification_fields_through(mock_api, client):
    route = mock_api.post("/api/sources/import").respond(200, json={"success": True})
    entry = {"name": "ERP", "slug": "erp", "verificationMethod": "header",
             "verificationHeader": "X-Webhook-Token"}
    client.sources.import_sources([entry])
    assert sent_body(route)["sources"] == [entry]


def test_header_auth_refusal_surfaces_the_api_message(mock_api, client):
    message = ("wise is verified with the key it publishes, so it can't use bearer auth. "
               'Keep verificationMethod "signature".')
    mock_api.patch("/api/sources/src_1").respond(400, json={"error": message})
    with pytest.raises(ValidationError) as exc:
        client.sources.update("src_1", {"verificationMethod": "bearer"})
    assert "wise is verified" in str(exc.value)


@pytest.mark.parametrize("model", [CreateSourceParams, UpdateSourceParams])
def test_the_credential_stays_out_of_repr_with_header_auth(model):
    extra = {"name": "ERP", "slug": "erp"} if model is CreateSourceParams else {}
    params = model(**extra, verification_method="basic", signing_secret=CREDENTIAL)
    assert CREDENTIAL not in repr(params) and CREDENTIAL not in str(params)
    assert "verification_method='basic'" in repr(params)


def test_a_validation_error_leaves_the_credential_out():
    with pytest.raises(PydanticValidationError) as exc:
        SourceWithSecret.model_validate({**SOURCE, "signingSecret": CREDENTIAL,
                                         "verificationHeader": ["not", "a", "string"]})
    assert CREDENTIAL not in str(exc.value)
