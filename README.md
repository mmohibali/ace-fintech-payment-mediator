# Fintech Payment Gateway Mediator — IBM ACE, IBM MQ & Legacy SOAP

An enterprise **REST-to-SOAP Integration Mediator** built on **IBM App Connect Enterprise (ACE)**, **IBM MQ**, and **Docker Compose**. It exposes modern OpenAPI 3.0 REST/JSON endpoints, translates requests into contract-first legacy **SOAP 1.1 / XML** calls against a Core Banking backend, maps SOAP Faults into structured HTTP error responses, and asynchronously publishes **PCI/PII-masked compliance audit events** to IBM MQ.

---

## System Architecture

```mermaid
flowchart LR
    Client["Modern Client / API Consumer<br/>(REST / JSON)"]

    subgraph ACE["IBM App Connect Enterprise (PAYMENT_GATEWAY_IS :7800)"]
        direction TB
        HTTPIn["HTTPInput<br/>/api/v1/transfers<br/>/api/v1/accounts/*"]
        ESQLReq["ESQL Compute<br/>JSON → SOAP 1.1 XML<br/>+ Correlation Header"]
        HTTPReq["HTTPRequest<br/>SOAP 1.1 Invoker"]
        ESQLResp["ESQL Compute<br/>SOAP → JSON<br/>+ IBAN Masking"]
        ESQLFault["ESQL Compute<br/>BLOB SOAP Fault →<br/>HTTP 400 / 404 / 502"]
        MQOut["MQOutput<br/>{MQPolicyProject}:QM1Policy"]
        HTTPReply["HTTPReply<br/>REST / JSON"]

        HTTPIn --> ESQLReq --> HTTPReq
        HTTPReq -->|Out| ESQLResp
        HTTPReq -->|Error| ESQLFault
        ESQLResp -->|out| HTTPReply
        ESQLResp -->|out1| MQOut
        ESQLFault --> HTTPReply
    end

    SOAP["Core Banking SOAP Service<br/>(Java 17 / Spring-WS :8081)"]

    subgraph MQ["IBM MQ Queue Manager (QM1 :1414)"]
        AuditQ["AUDIT.TRANSFERS.Q<br/>(Persistent, BOTHRESH=3)"]
        DLQ["AUDIT.TRANSFERS.DLQ<br/>(Backout / Dead-Letter)"]
        AuditQ -.->|Backout| DLQ
    end

    Client -->|HTTP POST / GET| HTTPIn
    HTTPReq -->|SOAP 1.1 / XML| SOAP
    MQOut -->|Async Persistent MQI| AuditQ
    HTTPReply -->|JSON Response| Client
```

---

## Enterprise Integration Patterns Implemented

| Pattern / Capability | Implementation Details |
| :--- | :--- |
| **Protocol Mediation (REST ↔ SOAP)** | Translates REST/JSON payloads into SOAP 1.1 XML envelopes (`XMLNSC` domain) and maps repeating XML elements (`<transactions>`) back into JSON arrays using **ESQL**. |
| **Asynchronous Audit Logging (IBM MQ)** | Uses `PROPAGATE TO TERMINAL 'out1'` to fire persistent (`MQPER_PERSISTENT`), UTF-8 (`CCSID 1208`) JSON audit events to `AUDIT.TRANSFERS.Q` without blocking the synchronous response flow. |
| **PCI / PII Data Masking** | Custom ESQL `MaskIban()` utility masks account numbers before writing to IBM MQ (e.g., `PK36****************6702`). |
| **End-to-End Distributed Tracing** | Propagates `X-Correlation-ID` across every hop: HTTP Input Header → SOAP `<RequestMetadataHeader>` → IBM MQ `MQMD.CorrelId` → HTTP Reply Header. |
| **SOAP Fault Translation** | Intercepts HTTP 500 SOAP Faults on the `HTTPRequest` Error terminal, parses raw `BLOB` XML payloads, and maps `BankingServiceFault` codes (`ERR_INSUFFICIENT_FUNDS`, `ERR_ACCOUNT_NOT_FOUND`) to HTTP `400` / `404` / `502` JSON responses. |
| **Infrastructure as Code (IaC)** | Fully containerized 3-tier stack (`docker-compose.yml`), automated IBM MQ queue & `AUTHREC` provisioning (`mq/20-audit-queues.mqsc`), externalized `MQEndpoint` policy (`QM1Policy.policyxml`), and one-command deployment (`scripts/deploy-ace.cmd`). |

---

## Repository Structure

```text
ace-fintech-payment-mediator/
├── ace/
│   ├── MQPolicyProject/
│   │   ├── policy.descriptor
│   │   └── QM1Policy.policyxml            # Externalized MQ client endpoint & credentials policy
│   └── PaymentGatewayMediator/
│       ├── application.descriptor
│       ├── ExecuteTransfer.msgflow        # POST /api/v1/transfers flow
│       ├── ExecuteTransfer.esql           # REST->SOAP, IBAN masking, MQ audit & Fault ESQL
│       ├── GetAccountStatement.msgflow    # GET /api/v1/accounts/{iban}/statement flow
│       └── GetAccountStatement.esql       # Path extraction, XML->JSON array & 404 Fault ESQL
├── mq/
│   └── 20-audit-queues.mqsc               # Auto-provisions AUDIT.TRANSFERS.Q, DLQ & AUTHREC
├── openapi/
│   └── payment-gateway-api.yaml           # Contract-first OpenAPI 3.0.3 specification
├── scripts/
│   ├── deploy-ace.cmd                     # Configures mqsisetdbparms & deploys ACE artifacts
│   └── test-e2e.py                        # Zero-dependency 5-scenario E2E integration suite
└── docker-compose.yml                     # 3-tier stack: IBM ACE + IBM MQ + Java SOAP
```

---

## Quickstart (Run Locally in 3 Steps)

### Prerequisites
* **Docker Desktop** running locally.
* **Core Banking SOAP Image (`core-banking-soap-service:1.0`)** built from the companion repository: [core-banking-soap-service](https://github.com/mmohibali/core-banking-soap-service).
* **Python 3.x** (standard library only) for running the E2E verification script.

### 1. Start the 3-Tier Enterprise Stack
```cmd
docker compose up -d
```
Wait ~20 seconds for IBM MQ (`QM1`), Core Banking SOAP (`:8081`), and IBM ACE (`PAYMENT_GATEWAY_IS`) to initialize.

### 2. Configure MQ Credentials & Deploy IBM ACE Flows
```cmd
scripts\deploy-ace.cmd
```

### 3. Run the Automated End-to-End Test Suite
```cmd
python scripts\test-e2e.py
```

**Verified Output:**
```text
[PASS] 1. POST /transfers (Happy Path) -> 200 OK | TXN-119E5597 | Balance: 236000.0
[PASS] 2. IBM MQ AUDIT.TRANSFERS.Q -> Persisted, IBAN-masked audit event verified
[PASS] 3. POST /transfers (Overdraft Fault) -> 400 | ERR_INSUFFICIENT_FUNDS
[PASS] 4. GET /accounts/{iban}/statement -> 200 OK | Balance: 236000.0 | Txns: 4
[PASS] 5. GET /accounts/{iban}/statement (Invalid IBAN) -> 404 | ERR_ACCOUNT_NOT_FOUND

ALL 5 END-TO-END INTEGRATION TESTS PASSED!
```

---

## Live Admin Dashboards & Endpoints

| Service | URL | Credentials / Notes |
| :--- | :--- | :--- |
| **IBM ACE REST API** | `http://localhost:7800/api/v1/transfers` | `POST` JSON transfer |
| **IBM ACE Statement API** | `http://localhost:7800/api/v1/accounts/{iban}/statement` | `GET` JSON statement |
| **IBM ACE Web UI** | `http://localhost:7600` | No auth (dev mode) |
| **IBM MQ Web Console** | `https://localhost:9443/ibmmq/console/` | `admin` / `passw0rd` |
| **Legacy SOAP WSDL** | `http://localhost:8081/ws/core-banking.wsdl` | Contract-first WSDL/XSD |