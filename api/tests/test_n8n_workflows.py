"""Static checks of the exported n8n workflows and signing credentials in ../n8n.

n8n itself is not run here (CI has no n8n); these tests pin the properties the API's
contract depends on (docs/adr/0005): every call is signed over the exact bytes sent, URLs
come from the environment, replies go only to the address the API returns, no secrets
or credential data are exported, and failures end in an explicit error branch.
"""

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

N8N_DIR = Path(__file__).resolve().parents[2] / "n8n"
WORKFLOWS_DIR = N8N_DIR / "workflows"
SIGNING_CREDENTIALS_FILE = N8N_DIR / "credentials" / "signing.json"
INTAKE_FILE = "email-intake.json"
OUTBOX_FILE = "reply-outbox.json"

INTAKE_SIGNING_CREDENTIAL = "Copilot intake signing"
OUTBOX_SIGNING_CREDENTIAL = "Copilot outbox signing"

SIGNED_STRING = "={{ 'v1:' + $json.timestamp + ':POST:' + $json.path + ':' + $json.body }}"
SIGNED_URL = "={{ $env.COPILOT_API_URL + $json.path }}"
SIGNED_BODY = "={{ $json.body }}"

# Keys that would carry credential data if a credential were exported with a workflow.
SECRET_KEYS = re.compile(r"password|secret|token|apikey|api_key|privatekey|hmacsecret", re.I)
# Long runs of key-like characters: hex digests, base64 keys, urlsafe tokens.
SECRET_SHAPE = re.compile(r"[A-Za-z0-9+/_=]{32,}")
REPLY_TO = re.compile(r"reply[\s_-]?to", re.I)

Workflow = dict[str, Any]
Node = dict[str, Any]


def load(filename: str) -> Workflow:
    document: Workflow = json.loads((WORKFLOWS_DIR / filename).read_text(encoding="utf-8"))
    return document


@pytest.fixture(params=[INTAKE_FILE, OUTBOX_FILE])
def workflow(request: pytest.FixtureRequest) -> Workflow:
    return load(request.param)


@pytest.fixture
def intake() -> Workflow:
    return load(INTAKE_FILE)


@pytest.fixture
def outbox() -> Workflow:
    return load(OUTBOX_FILE)


def nodes_of(workflow: Workflow, node_type: str) -> list[Node]:
    return [node for node in workflow["nodes"] if node["type"] == f"n8n-nodes-base.{node_type}"]


def node_named(workflow: Workflow, name: str) -> Node:
    matches: list[Node] = [node for node in workflow["nodes"] if node["name"] == name]
    assert len(matches) == 1, f"expected one node named {name!r}"
    return matches[0]


def targets(workflow: Workflow, name: str, output: int = 0) -> list[str]:
    """Names of the nodes connected to `output` of node `name`."""
    outputs: list[list[dict[str, Any]] | None] = (
        workflow["connections"].get(name, {}).get("main", [])
    )
    if output >= len(outputs):
        return []
    return [str(link["node"]) for link in outputs[output] or []]


def sources(workflow: Workflow, name: str) -> list[str]:
    return [
        source
        for source, links in workflow["connections"].items()
        for output in links.get("main", [])
        for link in output or []
        if link["node"] == name
    ]


def reachable(workflow: Workflow, start: list[str]) -> set[str]:
    seen: set[str] = set()
    pending = list(start)
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        seen.add(name)
        for output in workflow["connections"].get(name, {}).get("main", []):
            pending.extend(link["node"] for link in output or [])
    return seen


def strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def keys(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from keys(item)


# --- Both workflows -------------------------------------------------------------------


def test_workflow_parses_with_unique_node_names(workflow: Workflow) -> None:
    names = [node["name"] for node in workflow["nodes"]]
    assert len(names) == len(set(names))
    for source, links in workflow["connections"].items():
        assert source in names
        for output in links["main"]:
            assert all(link["node"] in names for link in output or [])


def test_workflow_is_exported_inactive(workflow: Workflow) -> None:
    assert workflow["active"] is False


def test_no_instance_or_webhook_identifiers(workflow: Workflow) -> None:
    exported_keys = set(keys(workflow))
    assert not exported_keys & {"instanceId", "webhookId", "versionId", "shared", "homeProject"}
    assert "meta" not in workflow


def test_credentials_are_referenced_by_name_only(workflow: Workflow) -> None:
    for node in workflow["nodes"]:
        for reference in node.get("credentials", {}).values():
            assert set(reference) == {"id", "name"}
            assert reference["id"] is None, f"{node['name']} exports a credential id"
            assert reference["name"].strip()


def test_no_secret_looking_data(workflow: Workflow) -> None:
    assert not [key for key in keys(workflow) if SECRET_KEYS.search(key)]
    for value in strings(workflow):
        assert not SECRET_SHAPE.search(value), f"secret-like string: {value[:40]!r}"


def test_no_hardcoded_hosts(workflow: Workflow) -> None:
    for value in strings(workflow):
        for host_marker in ("http://", "https://", "localhost", "127.0.0.1"):
            assert host_marker not in value, value[:60]


def test_every_api_call_is_signed_over_the_bytes_it_sends(workflow: Workflow) -> None:
    requests = nodes_of(workflow, "httpRequest")
    assert requests
    for request in requests:
        params = request["parameters"]
        assert params["method"] == "POST"
        assert params["url"] == SIGNED_URL
        # A raw body: the signed string itself, never an object n8n would re-serialise.
        assert params["contentType"] == "raw"
        assert params["rawContentType"] == "application/json"
        assert params["body"] == SIGNED_BODY
        headers = {h["name"]: h["value"] for h in params["headerParameters"]["parameters"]}
        assert headers == {
            "X-Copilot-Timestamp": "={{ String($json.timestamp) }}",
            "X-Copilot-Signature": "={{ 'v1=' + $json.signature }}",
        }
        assert request.get("onError") == "continueErrorOutput"
        assert targets(workflow, request["name"], 1), f"{request['name']} has no error branch"

        signer = node_named(workflow, sources(workflow, request["name"])[0])
        assert signer["type"] == "n8n-nodes-base.crypto"
        assert signer["parameters"]["action"] == "hmac"
        assert signer["parameters"]["type"] == "SHA256"
        assert signer["parameters"]["encoding"] == "hex"
        assert signer["parameters"]["dataPropertyName"] == "signature"
        assert signer["parameters"]["value"] == SIGNED_STRING


def test_no_node_reads_reply_to(workflow: Workflow) -> None:
    for node in workflow["nodes"]:
        for value in [*strings(node["parameters"]), *keys(node["parameters"])]:
            assert not REPLY_TO.search(value), f"{node['name']} mentions Reply-To"


# --- Intake ---------------------------------------------------------------------------


def test_intake_signs_with_the_intake_secret(intake: Workflow) -> None:
    for signer in [n for n in nodes_of(intake, "crypto") if n["parameters"]["action"] == "hmac"]:
        assert signer["credentials"]["crypto"]["name"] == INTAKE_SIGNING_CREDENTIAL


def test_intake_has_imap_and_manual_triggers_into_one_path(intake: Workflow) -> None:
    (imap,) = nodes_of(intake, "emailReadImap")
    (manual,) = nodes_of(intake, "manualTrigger")
    assert imap["parameters"]["format"] == "resolved"
    (normalise,) = targets(intake, imap["name"])
    assert normalise in reachable(intake, [manual["name"]])


def test_intake_takes_the_sender_from_the_from_header(intake: Workflow) -> None:
    normalise = node_named(intake, "Normalise email")
    fields = {a["name"]: a["value"] for a in normalise["parameters"]["assignments"]["assignments"]}
    assert fields["from_email"] == "={{ String($json.from?.value?.[0]?.address ?? '').trim() }}"


def test_intake_body_has_the_webhook_fields_only(intake: Workflow) -> None:
    build = node_named(intake, "Build request body")
    fields = {a["name"]: a["value"] for a in build["parameters"]["assignments"]["assignments"]}
    assert fields["path"] == "/webhooks/email"
    body_keys = set(re.findall(r"(\w+): ", fields["body"]))
    assert body_keys == {
        "message_id",
        "from_email",
        "from_name",
        "subject",
        "text",
        "received_at",
        "source",
    }
    assert "source: 'n8n'" in fields["body"]


def test_intake_retries_by_signing_again_and_ends_in_an_error(intake: Workflow) -> None:
    (request,) = nodes_of(intake, "httpRequest")
    # Retries go through the loop below (re-signed, with backoff), not n8n's node retry,
    # which would resend the same timestamp and retry 4xx responses too.
    assert not request.get("retryOnFail")
    on_error = reachable(intake, targets(intake, request["name"], 1))
    waits = [n["name"] for n in nodes_of(intake, "wait") if n["name"] in on_error]
    assert waits, "the error branch has no backoff"
    signer = sources(intake, request["name"])[0]
    assert signer in reachable(intake, waits), "a retry must be signed again"
    stops = [n for n in nodes_of(intake, "stopAndError") if n["name"] in on_error]
    assert stops, "exhausted retries and 4xx must end in a Stop and Error node"
    for stop in stops:
        assert "body" not in stop["parameters"]["errorMessage"]
        assert "text" not in stop["parameters"]["errorMessage"]


# --- Outbox ---------------------------------------------------------------------------


def test_outbox_signs_with_the_outbox_secret(outbox: Workflow) -> None:
    signers = [n for n in nodes_of(outbox, "crypto") if n["parameters"]["action"] == "hmac"]
    assert len(signers) == 2
    for signer in signers:
        assert signer["credentials"]["crypto"]["name"] == OUTBOX_SIGNING_CREDENTIAL


def test_outbox_sends_only_to_the_claimed_address(outbox: Workflow) -> None:
    (send,) = nodes_of(outbox, "emailSend")
    params = send["parameters"]
    assert params["toEmail"] == "={{ $json.to }}"
    assert params["subject"] == "={{ $json.subject }}"
    assert params["text"] == "={{ $json.text }}"
    assert params["emailFormat"] == "text"
    assert set(params["options"]) == {"appendAttribution"}  # no cc, bcc or other recipient
    claim = node_named(outbox, "POST /outbox/claim")
    (gate,) = sources(outbox, send["name"])
    assert sources(outbox, gate) == [claim["name"]]
    assert targets(outbox, claim["name"], 0) == [gate]


def test_outbox_sends_at_most_once_and_reports_both_outcomes(outbox: Workflow) -> None:
    (send,) = nodes_of(outbox, "emailSend")
    assert not send.get("retryOnFail")
    assert send.get("onError") == "continueErrorOutput"
    (sent,) = targets(outbox, send["name"], 0)
    (failed,) = targets(outbox, send["name"], 1)
    result = node_named(outbox, "POST result")
    assert result["name"] in reachable(outbox, [sent])
    assert result["name"] in reachable(outbox, [failed])
    bodies = {
        name: next(
            a["value"]
            for a in node_named(outbox, name)["parameters"]["assignments"]["assignments"]
            if a["name"] == "body"
        )
        for name in (sent, failed)
    }
    assert "sent: true" in bodies[sent]
    assert "error" not in bodies[sent]
    assert "sent: false" in bodies[failed]


def test_outbox_failed_claim_sends_nothing(outbox: Workflow) -> None:
    claim = node_named(outbox, "POST /outbox/claim")
    on_error = reachable(outbox, targets(outbox, claim["name"], 1))
    assert on_error
    assert all(node_named(outbox, name)["type"] != "n8n-nodes-base.emailSend" for name in on_error)
    assert any(node_named(outbox, n)["type"] == "n8n-nodes-base.stopAndError" for n in on_error)


def test_outbox_claims_only_with_a_sender_address(outbox: Workflow) -> None:
    claim_path = reachable(outbox, ["New claim id"])
    assert "POST /outbox/claim" in claim_path
    triggers = [n["name"] for n in outbox["nodes"] if n["type"].endswith("Trigger")]
    for trigger in triggers:
        assert targets(outbox, trigger) == ["Sender configured?"]
    assert targets(outbox, "Sender configured?", 0) == ["New claim id"]


# --- Signing credentials --------------------------------------------------------------


def test_signing_credentials_hold_env_references_not_secrets() -> None:
    credentials = json.loads(SIGNING_CREDENTIALS_FILE.read_text(encoding="utf-8"))
    by_name = {credential["name"]: credential for credential in credentials}
    assert set(by_name) == {INTAKE_SIGNING_CREDENTIAL, OUTBOX_SIGNING_CREDENTIAL}
    expected = {
        INTAKE_SIGNING_CREDENTIAL: "={{ $env.WEBHOOK_SECRET }}",
        OUTBOX_SIGNING_CREDENTIAL: "={{ $env.OUTBOX_SECRET }}",
    }
    for name, credential in by_name.items():
        assert credential["type"] == "crypto"
        assert credential["data"] == {"hmacSecret": expected[name]}
