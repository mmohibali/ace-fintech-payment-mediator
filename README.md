# Fintech Payment Gateway Mediator — IBM ACE, IBM MQ & Legacy SOAP

An enterprise **REST-to-SOAP Integration Mediator** built on **IBM App Connect Enterprise (ACE)**, **IBM MQ**, and **Docker Compose**, paired with an **IBM Carbon Observability Console**. It exposes modern OpenAPI 3.0 REST/JSON endpoints, translates requests into contract-first legacy **SOAP 1.1 / XML** calls against a Core Banking backend, maps SOAP Faults into structured HTTP error responses, and asynchronously publishes **PCI/PII-masked compliance audit events** to IBM MQ.

---

## Live Demo

https://github.com/user-attachments/assets/b648bf18-8a15-4560-822d-f1e96fd47d1f

> **Walkthrough:** Executes a live `POST /api/v1/transfers` settlement through IBM ACE (`ExecuteTransfer.msgflow`) into the Java SOAP backend, inspects the mediated `REST JSON → SOAP 1.1 XML → HTTPReply` wire diff, triggers an HTTP `400` `ERR_INSUFFICIENT_FUNDS` SOAP Fault translation, and verifies the persisted, IBAN-masked audit event in IBM MQ (`QM1 / AUDIT.TRANSFERS.Q`).

### Execution & Audit Previews

| Happy-Path Mediation (`200 OK` + MQ) | SOAP Fault Translation (`400`) | IBM MQ Audit Browser (`QM1`) |
| :---: | :---: | :---: |
| ![Happy-Path Flow](docs/media/flow-happy-path.png) | ![SOAP Fault Flow](docs/media/flow-fault-path.png) | ![IBM MQ Audit Browser](docs/media/mq-browser.png) |

---

## System Architecture

```mermaid
flowchart LR
    UI["Payment Gateway Console<br/>(IBM Carbon UI :3000)"]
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

    UI -->|Proxy REST / Live MQ Browse| HTTPIn
    Client -->|HTTP POST / GET| HTTPIn
    HTTPReq -->|SOAP 1.1 / XML| SOAP
    MQOut -->|Async Persistent MQI| AuditQ
    HTTPReply -->|JSON Response| Client
```

---

## Live Observability Console (`http://localhost:3000`)

Built with the **IBM Carbon Design System** (Gray-100 / Gray-10 live theme toggle) and served via a zero-dependency Python proxy (`frontend/server.py`):

* **Gateway Workbench:** Live SCBL/HABB ledger balances, 5-stage mediation stepper, one-click scenario presets (`200 OK`, `400 Overdraft`, `404 Invalid IBAN`), Chart.js transaction volume histogram, and recent MQ audit feed.
* **Flow & Wire Inspector:** Interactive orthogonal SVG schematic of `ExecuteTransfer.msgflow` and `GetAccountStatement.msgflow` with click-to-inspect ACE node specs (`ComIbmComputeNode`, `ComIbmMQOutputNode`, policy bindings) and a chronological `01 REST Ingress → 02 SOAP 1.1 XML → 03 Gateway Egress` payload diff.
* **IBM MQ Audit Browser:** Searchable non-destructive browser for `QM1 / AUDIT.TRANSFERS.Q` (`amqsbcg`) with full `MQMD` descriptor and PCI-masked JSON payload inspection.
* **One-Click Live Demo:** Choreographs a full settlement, SOAP wire capture, overdraft fault translation, and MQ audit inspection automatically.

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
├── docs/
│   └── media/                             # Console screenshots for README gallery
├── frontend/
│   ├── server.py                          # Zero-dependency proxy to ACE :7800 & live MQ browser
│   └── index.html                         # IBM Carbon (G100/G10) Gateway Console & Wire Inspector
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

## Quickstart (Run Locally)

### Prerequisites
* **Docker Desktop** running locally.
* **Core Banking SOAP Image (`core-banking-soap-service:1.0`)** built from the companion repository: [core-banking-soap-service](https://github.com/mmohibali/core-banking-soap-service).
* **Python 3.x** (standard library only) for the console server and E2E verification script.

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

### 4. Launch the Live Observability Console
```cmd
python frontend\server.py
```
Open **`http://localhost:3000`** and click **Run live demo** in the top-right header to watch a full REST → ACE → SOAP → MQ settlement and SOAP Fault trace in real time.

---

## Live Admin Dashboards & Endpoints

| Service | URL | Credentials / Notes |
| :--- | :--- | :--- |
| **Payment Gateway Console** | `http://localhost:3000` | IBM Carbon UI (G100 / G10 toggle) |
| **IBM ACE REST API** | `http://localhost:7800/api/v1/transfers` | `POST` JSON transfer |
| **IBM ACE Statement API** | `http://localhost:7800/api/v1/accounts/{iban}/statement` | `GET` JSON statement |
| **IBM ACE Web UI** | `http://localhost:7600` | No auth (dev mode) |
| **IBM MQ Web Console** | `https://localhost:9443/ibmmq/console/` | `admin` / `passw0rd` |
| **Legacy SOAP WSDL** | `http://localhost:8081/ws/core-banking.wsdl` | Contract-first WSDL/XSD |

---

## End-to-End IBM SOA Portfolio Suite

| Layer | Repository | Role |
| :--- | :--- | :--- |
| **1. Synchronous Mediation** | [`ace-fintech-payment-mediator`](https://github.com/mmohibali/ace-fintech-payment-mediator) | REST-to-SOAP gateway in IBM ACE v11 with IBAN masking, SOAP Fault translation, and async MQ audit logging |
| **2. Event-Driven Backbone** | [`ace-mq-pubsub-router`](https://github.com/mmohibali/ace-mq-pubsub-router) | Content-based ESQL Pub/Sub router consuming `AUDIT.TRANSFERS.Q`, fanning out via MQ wildcards, with `BOTHRESH(3)` DLQ recovery |
| **3. Legacy Core Backend** | [`core-banking-soap-service`](https://github.com/mmohibali/core-banking-soap-service) | Contract-first SOAP 1.1 / XSD / WSDL Core Banking ledger in Java 17 (Spring-WS) with XXE-hardened XSLT & SoapUI suite |
