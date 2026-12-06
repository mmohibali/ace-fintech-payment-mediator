import json
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
import re

BASE_URL = "http://localhost:7800/api/v1"


def http_json(method, path, payload=None, corr_id=None):
    url = f"{BASE_URL}{path}"
    headers = {"Accept": "application/json"}
    if corr_id:
        headers["X-Correlation-ID"] = corr_id
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8")), dict(resp.headers)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8")), dict(e.headers)


def run_tests():
    # 1. Happy-path REST -> SOAP Transfer -> Async IBM MQ Audit
    corr_1 = str(uuid.uuid4())
    status, body, _ = http_json(
        "POST",
        "/transfers",
        {
            "idempotencyKey": str(uuid.uuid4()),
            "sourceIban": "PK36SCBL0000001123456702",
            "destinationIban": "PK42HABB0000009988776601",
            "amount": 500.00,
            "currency": "PKR",
            "referenceNote": "Automated E2E Test",
        },
        corr_id=corr_1,
    )
    assert status == 200, f"Expected 200, got {status}: {body}"
    assert body["status"] == "COMPLETED"
    assert body["auditQueued"] is True
    assert body["correlationId"] == corr_1
    print(f"[PASS] 1. POST /transfers (Happy Path) -> 200 OK | {body['transactionId']} | Balance: {body['sourceNewBalance']}")

    # 2. Verify IBAN-masked audit event landed in IBM MQ (AUDIT.TRANSFERS.Q)
    mq_raw = subprocess.check_output(
        ["docker", "exec", "fintech-ibmmq", "/opt/mqm/samp/bin/amqsbcg", "AUDIT.TRANSFERS.Q", "QM1"],
        text=True,
    )
    mq_payloads = "".join(re.findall(r"^[0-9A-Fa-f]{8}:.*? {2,}'(.*)'\s*$", mq_raw, re.MULTILINE))
    assert body["transactionId"] in mq_payloads, "Transaction ID not found in AUDIT.TRANSFERS.Q"
    assert "PK36****************6702" in mq_payloads, "Masked source IBAN not found in MQ audit payload"
    assert '"amount":500' in mq_payloads, "Decimal amount check failed in MQ payload"
    print("[PASS] 2. IBM MQ AUDIT.TRANSFERS.Q -> Persisted, IBAN-masked audit event verified")

    # 3. Negative SOAP Fault -> HTTP 400 (ERR_INSUFFICIENT_FUNDS)
    corr_2 = str(uuid.uuid4())
    status, body, _ = http_json(
        "POST",
        "/transfers",
        {
            "idempotencyKey": str(uuid.uuid4()),
            "sourceIban": "PK36SCBL0000001123456702",
            "destinationIban": "PK42HABB0000009988776601",
            "amount": 9999999.00,
            "currency": "PKR",
            "referenceNote": "Overdraft Fault Test",
        },
        corr_id=corr_2,
    )
    assert status == 400, f"Expected 400, got {status}: {body}"
    assert body["errorCode"] == "ERR_INSUFFICIENT_FUNDS"
    assert body["correlationId"] == corr_2
    print(f"[PASS] 3. POST /transfers (Overdraft Fault) -> 400 | {body['errorCode']}")

    # 4. Happy-path GET /accounts/{iban}/statement (SOAP XML -> JSON Array)
    corr_3 = str(uuid.uuid4())
    status, body, _ = http_json("GET", "/accounts/PK36SCBL0000001123456702/statement", corr_id=corr_3)
    assert status == 200, f"Expected 200, got {status}: {body}"
    assert body["iban"] == "PK36SCBL0000001123456702"
    assert isinstance(body["transactions"], list) and len(body["transactions"]) >= 1
    assert body["correlationId"] == corr_3
    print(f"[PASS] 4. GET /accounts/{{iban}}/statement -> 200 OK | Balance: {body['currentBalance']} | Txns: {len(body['transactions'])}")

    # 5. Negative GET /accounts/{iban}/statement -> HTTP 404 (ERR_ACCOUNT_NOT_FOUND)
    corr_4 = str(uuid.uuid4())
    status, body, _ = http_json("GET", "/accounts/PK00INVALID000000000000/statement", corr_id=corr_4)
    assert status == 404, f"Expected 404, got {status}: {body}"
    assert body["errorCode"] == "ERR_ACCOUNT_NOT_FOUND"
    assert body["correlationId"] == corr_4
    print(f"[PASS] 5. GET /accounts/{{iban}}/statement (Invalid IBAN) -> 404 | {body['errorCode']}")

    print("\nALL 5 END-TO-END INTEGRATION TESTS PASSED!")


if __name__ == "__main__":
    try:
        run_tests()
    except AssertionError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        sys.exit(1)