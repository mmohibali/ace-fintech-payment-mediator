import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ACE_BASE = "http://localhost:7800"
SOAP_WSDL = "http://localhost:8081/ws/core-banking.wsdl"
FRONTEND_DIR = os.path.dirname(os.path.abspath(__file__))


def browse_mq_audit_queue():
    """Non-destructively browse AUDIT.TRANSFERS.Q via amqsbcg and decode UTF-8 payloads."""
    try:
        raw = subprocess.check_output(
            ["docker", "exec", "fintech-ibmmq", "/opt/mqm/samp/bin/amqsbcg", "AUDIT.TRANSFERS.Q", "QM1"],
            text=True,
            stderr=subprocess.STDOUT,
            timeout=10,
        )
    except Exception as exc:
        return {"ok": False, "error": str(exc), "messages": []}

    blocks = raw.split("MQGET of message number ")
    messages = []
    for block in blocks[1:]:
        msg_num_match = re.match(r"(\d+)", block)
        msg_num = int(msg_num_match.group(1)) if msg_num_match else len(messages) + 1

        correl_match = re.search(r"CorrelId\s*:\s*X'([0-9A-Fa-f]+)'", block)
        persist_match = re.search(r"Persistence\s*:\s*(\d+)", block)
        date_match = re.search(r"PutDate\s*:\s*'(\d+)'\s+PutTime\s*:\s*'(\d+)'", block)

        hex_parts = re.findall(r"^[0-9A-Fa-f]{8}:\s+([0-9A-Fa-f ]+?)\s{2,}'", block, re.MULTILINE)
        raw_bytes = bytes.fromhex("".join(hex_parts).replace(" ", "")) if hex_parts else b""
        text_payload = raw_bytes.decode("utf-8", errors="replace").strip()

        try:
            parsed = json.loads(text_payload)
        except Exception:
            parsed = {"raw": text_payload}

        messages.append(
            {
                "index": msg_num,
                "correlIdHex": correl_match.group(1) if correl_match else "",
                "persistent": (persist_match.group(1) == "1") if persist_match else False,
                "putTimestamp": f"{date_match.group(1)} {date_match.group(2)}" if date_match else "",
                "payload": parsed,
            }
        )

    messages.reverse()  # Newest first
    return {"ok": True, "depth": len(messages), "messages": messages}


def check_health():
    status = {"ace": False, "soap": False, "mq": False, "mqDepth": 0}
    try:
        with urllib.request.urlopen("http://localhost:7600/apiv2", timeout=2) as r:
            status["ace"] = r.status == 200
    except Exception:
        pass

    try:
        with urllib.request.urlopen(SOAP_WSDL, timeout=2) as r:
            status["soap"] = r.status == 200
    except Exception:
        pass

    mq = browse_mq_audit_queue()
    status["mq"] = mq["ok"]
    status["mqDepth"] = mq.get("depth", 0)
    return status


class GatewayUIHandler(BaseHTTPRequestHandler):
    def _send_json(self, code, data, extra_headers=None):
        body = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _proxy_to_ace(self, method):
        target = f"{ACE_BASE}{self.path}"
        headers = {"Accept": "application/json"}
        corr_id = self.headers.get("X-Correlation-ID")
        if corr_id:
            headers["X-Correlation-ID"] = corr_id

        payload = None
        if method == "POST":
            length = int(self.headers.get("Content-Length", 0))
            payload = self.rfile.read(length) if length > 0 else b""
            headers["Content-Type"] = "application/json"

        start = time.perf_counter()
        req = urllib.request.Request(target, data=payload, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
                raw = resp.read().decode("utf-8")
                self._send_json(
                    resp.status,
                    json.loads(raw),
                    {
                        "X-Proxy-Latency-Ms": str(elapsed_ms),
                        "X-Correlation-ID": resp.headers.get("X-Correlation-ID", corr_id or ""),
                    },
                )
        except urllib.error.HTTPError as e:
            elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
            raw = e.read().decode("utf-8")
            try:
                parsed = json.loads(raw)
            except Exception:
                parsed = {"status": e.code, "errorCode": "HTTP_ERROR", "message": raw}
            self._send_json(
                e.code,
                parsed,
                {
                    "X-Proxy-Latency-Ms": str(elapsed_ms),
                    "X-Correlation-ID": e.headers.get("X-Correlation-ID", corr_id or ""),
                },
            )
        except Exception as exc:
            self._send_json(503, {"status": 503, "errorCode": "ACE_UNREACHABLE", "message": str(exc)})

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            index_path = os.path.join(FRONTEND_DIR, "index.html")
            with open(index_path, "rb") as f:
                content = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        elif self.path == "/ui-api/health":
            self._send_json(200, check_health())
        elif self.path == "/ui-api/mq-audit":
            self._send_json(200, browse_mq_audit_queue())
        elif self.path.startswith("/api/v1/"):
            self._proxy_to_ace("GET")
        else:
            self._send_json(404, {"error": "Not found"})

    def do_POST(self):
        if self.path.startswith("/api/v1/"):
            self._proxy_to_ace("POST")
        else:
            self._send_json(404, {"error": "Not found"})

    def log_message(self, fmt, *args):
        print(f"[UI-Server] {self.address_string()} - {fmt % args}")


if __name__ == "__main__":
    port = 3000
    print(f"Fintech Payment Gateway Console running at http://localhost:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), GatewayUIHandler).serve_forever()