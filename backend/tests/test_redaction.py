"""Unit tests for log and evidence redaction before LLM calls."""

from __future__ import annotations

from app.redaction import redact_structure, redact_text


def test_redact_text_covers_all_sensitive_patterns() -> None:
    sample = (
        "Failed connecting to postgresql://admin:SuperPass99@10.0.4.12:5432/prod "
        "for user alice@example.com with api_key=my_secret_key_123 "
        "Authorization: Bearer tok_9876543210abcdef "
        "jwt=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyMSJ9.signature12345 "
        "gemini=AQ.FakeTestKey1234567890abcdefghij "
        "password=my-db-pass"
    )
    cleaned, counts = redact_text(sample)

    assert "SuperPass99" not in cleaned
    assert "10.0.4.12" not in cleaned
    assert "alice@example.com" not in cleaned
    assert "my_secret_key_123" not in cleaned
    assert "tok_9876543210abcdef" not in cleaned
    assert "signature12345" not in cleaned
    assert "AQ.FakeTestKey" not in cleaned
    assert "my-db-pass" not in cleaned

    assert counts["connection_strings"] == 1
    assert counts["emails"] == 1
    assert counts["bearer_tokens"] == 1
    assert counts["jwts"] == 1
    assert counts["api_keys"] >= 1
    assert counts["passwords_and_secrets"] >= 1


def test_redact_structure_nested_evidence() -> None:
    evidence = {
        "error_logs": [
            "ERROR login failed for bob@corp.io from 192.168.1.55",
            "ERROR token=secret_xyz_98765",
        ],
        "features": {"latency": 1.2, "cpu": 45.0},
    }
    cleaned, counts = redact_structure(evidence)
    assert "bob@corp.io" not in cleaned["error_logs"][0]
    assert "192.168.1.55" not in cleaned["error_logs"][0]
    assert "secret_xyz_98765" not in cleaned["error_logs"][1]
    assert cleaned["features"]["latency"] == 1.2
    assert counts["emails"] == 1
    assert counts["ip_addresses"] == 1
    assert counts["passwords_and_secrets"] == 1
