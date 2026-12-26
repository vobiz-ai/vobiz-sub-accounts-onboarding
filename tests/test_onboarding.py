"""Runs every step against a fake Vobiz API on this computer. Nothing is bought and no call is placed."""

import hashlib
import hmac
import json
import re
import stat
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent.parent))
import onboard  # noqa: E402
import server  # noqa: E402

MAIN, SUB = ("MA_TEST", "main-token"), ("SA_TEST", "sub-token")
NUMBER, OTHER = "+910000000001", "+910000000002"
ITEM = {"e164": NUMBER, "setup_fee": 100, "monthly_fee": 500, "currency": "INR", "minimum_commitment_months": 3}


class FakeVobiz(BaseHTTPRequestHandler):
    # Path -> (credentials the docs say to use, response)
    def routes(self):
        verified = self.server.verified
        return {
            "POST /accounts/MA_TEST/sub-accounts/": (MAIN, {"auth_credentials": {"auth_id": SUB[0], "auth_token": SUB[1]}}),
            "GET /accounts/MA_TEST/sub-accounts/SA_TEST": (MAIN, self.server.sub_account),
            "POST /sub-accounts/SA_TEST/kyc-sessions": (MAIN, {"widget_url": "https://kyc.example.com/x", "expires_at": "2030-01-01"}),
            "GET /sub-accounts/SA_TEST/kyc/status": (MAIN, {"kyc_status": "verified" if verified else "partial", "pan_status": "verified", "aadhaar_status": None}),
            "GET /Account/SA_TEST/inventory/numbers": (SUB, {"items": [ITEM]}),
            "POST /Account/SA_TEST/numbers/purchase-from-inventory": (SUB, {"number": ITEM}),
            "POST /Account/SA_TEST/Application/": (SUB, {"app_id": "123"}),
            "POST /Account/SA_TEST/numbers/%2B910000000001/application": (SUB, {"message": "ok"}),
            "POST /Account/SA_TEST/Call/": (SUB, {"request_uuid": "call-1"}),
            "GET /Account/SA_TEST/cdr": (SUB, {"data": [{"currency": "INR"}], "summary": {"totalCalls": 2, "total_billable_seconds": 90, "total_cost": 1.5}}),
        }

    def handle_any(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        key = f"{self.command} {self.path.split('?')[0]}"
        self.server.seen.append((key, json.loads(body) if body else None))
        credentials, reply = self.routes().get(key, (None, None))
        sent = (self.headers["X-Auth-ID"], self.headers["X-Auth-Token"])
        code = 404 if reply is None else 200 if sent == credentials else 401
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps(reply if code == 200 else {"detail": "no"}).encode())

    do_GET = do_POST = handle_any

    def log_message(self, *args):
        pass


@pytest.fixture
def api(monkeypatch, tmp_path):
    fake = ThreadingHTTPServer(("127.0.0.1", 0), FakeVobiz)
    fake.seen, fake.verified, fake.sub_account = [], False, {"kyc_calls_blocked": False}
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(onboard, "load_dotenv", lambda: None)
    monkeypatch.setenv("VOBIZ_AUTH_ID", MAIN[0])
    monkeypatch.setenv("VOBIZ_AUTH_TOKEN", MAIN[1])
    monkeypatch.setenv("PUBLIC_URL", "https://app.example.com/")
    yield fake
    fake.shutdown()
    fake.server_close()


def run(api, *argv):
    onboard.main(list(argv), api_url=f"http://127.0.0.1:{api.server_port}")


def create(api):
    run(api, "create", "cust-001", "--name", "Test Customer", "--email", "customer@example.com")


def answer(monkeypatch, text):
    monkeypatch.setattr("builtins.input", lambda _: text)


def sent(api, key):
    return [body for seen, body in api.seen if seen == key]


BUY = "POST /Account/SA_TEST/numbers/purchase-from-inventory"
CALL = "POST /Account/SA_TEST/Call/"


def test_full_flow(api, monkeypatch, capsys):
    answer(monkeypatch, "yes")
    create(api)
    run(api, "kyc", "cust-001")
    run(api, "status", "cust-001")
    run(api, "numbers", "cust-001")
    run(api, "buy", "cust-001", NUMBER)
    run(api, "connect", "cust-001")
    api.verified = True
    run(api, "status", "cust-001")
    run(api, "call", "cust-001", OTHER)
    run(api, "usage", "cust-001")

    body = sent(api, "POST /accounts/MA_TEST/sub-accounts/")[0]
    assert body["kyc_mode"] == "customer_use"
    assert re.fullmatch(r"customer\+[0-9a-f]{8}@example\.com", body["email"])
    assert sent(api, "POST /sub-accounts/SA_TEST/kyc-sessions")[0]["webhook_url"] == "https://app.example.com/kyc-webhook"
    assert sent(api, BUY) == [{"e164": NUMBER}]
    assert sent(api, CALL)[0]["from"] == "910000000001"
    output = capsys.readouterr().out
    for text in ("https://kyc.example.com/x", "Calls: blocked", "Calls: allowed", "3 months", "call-1", "Cost to you: 1.5 INR"):
        assert text in output
    assert MAIN[1] not in output and SUB[1] not in output


def test_customer_file_is_private(api):
    create(api)
    assert stat.S_IMODE(Path("customers.json").stat().st_mode) == 0o600


@pytest.mark.parametrize("reply", ["", "y", "no"])
def test_nothing_is_charged_without_yes(api, monkeypatch, reply):
    create(api)
    answer(monkeypatch, reply)
    run(api, "buy", "cust-001", NUMBER)
    assert sent(api, BUY) == []
    answer(monkeypatch, "yes")
    run(api, "buy", "cust-001", NUMBER)
    api.verified = True
    answer(monkeypatch, reply)
    run(api, "call", "cust-001", OTHER)
    assert sent(api, CALL) == []


@pytest.mark.parametrize("verified, sub_account", [(False, {"kyc_calls_blocked": False}), (True, {"kyc_calls_blocked": True})])
def test_no_call_before_kyc(api, monkeypatch, verified, sub_account):
    answer(monkeypatch, "yes")
    create(api)
    run(api, "buy", "cust-001", NUMBER)
    api.verified, api.sub_account = verified, sub_account
    with pytest.raises(SystemExit, match="KYC isn't verified"):
        run(api, "call", "cust-001", OTHER)
    assert sent(api, CALL) == []


def test_steps_do_not_repeat(api, monkeypatch):
    answer(monkeypatch, "yes")
    create(api)
    with pytest.raises(SystemExit, match="already has a sub-account"):
        create(api)
    run(api, "buy", "cust-001", NUMBER)
    with pytest.raises(SystemExit, match="already has"):
        run(api, "buy", "cust-001", NUMBER)
    run(api, "connect", "cust-001")
    run(api, "connect", "cust-001")
    assert len(sent(api, "POST /Account/SA_TEST/Application/")) == 1
    assert len(sent(api, BUY)) == 1


def test_clear_errors(api, monkeypatch):
    with pytest.raises(SystemExit, match="Run the create step first"):
        run(api, "kyc", "nobody")
    with pytest.raises(SystemExit, match="64 characters"):
        run(api, "create", "x", "--name", "X", "--email", "a" * 60 + "@example.com")
    monkeypatch.setenv("VOBIZ_AUTH_TOKEN", "wrong")
    with pytest.raises(SystemExit, match="returned 401"):
        create(api)
    monkeypatch.delenv("PUBLIC_URL")
    with pytest.raises(SystemExit, match="Set PUBLIC_URL"):
        create(api)


def test_kyc_webhook_checks_the_signature(monkeypatch):
    monkeypatch.setenv("VOBIZ_AUTH_TOKEN", MAIN[1])
    client = TestClient(server.app)
    body = json.dumps({"event": "kyc.completed", "account_auth_id": "SA_TEST"}).encode()
    signature = "sha256=" + hmac.new(MAIN[1].encode(), body, hashlib.sha256).hexdigest()
    assert client.post("/kyc-webhook", content=body, headers={"X-Vobiz-Signature": signature}).status_code == 200
    assert client.post("/kyc-webhook", content=body + b" ", headers={"X-Vobiz-Signature": signature}).status_code == 401
    assert client.post("/kyc-webhook", content=body).status_code == 401


def test_answer_returns_xml():
    response = TestClient(server.app).post("/answer")
    assert response.headers["content-type"].startswith("application/xml")
    assert "<Speak>" in response.text
