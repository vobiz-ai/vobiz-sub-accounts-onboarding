"""Receives KYC updates and answers the customer's calls."""

import hashlib
import hmac
import json
import os

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Response

load_dotenv()
app = FastAPI()

ANSWER_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Speak>Hello. This number is set up and working. Goodbye.</Speak>
</Response>"""


@app.post("/kyc-webhook")
async def kyc_webhook(request: Request):
    # Vobiz signs the raw body with your main account's Auth Token.
    body = await request.body()
    token = os.getenv("VOBIZ_AUTH_TOKEN", "")
    expected = "sha256=" + hmac.new(token.encode(), body, hashlib.sha256).hexdigest()
    received = request.headers.get("X-Vobiz-Signature", "")
    if not token or not hmac.compare_digest(expected.encode(), received.encode()):
        raise HTTPException(status_code=401, detail="Bad signature")
    event = json.loads(body)
    # In your app: update the customer here, and check KYC status before you allow calls.
    print(f"{event['event']} for {event['account_auth_id']}", flush=True)
    return {"ok": True}


@app.get("/kyc-done")
async def kyc_done():
    return Response("Thanks. You can close this page.", media_type="text/plain")


@app.post("/answer")
async def answer():
    # Replace this with your own call flow, such as a <Stream> to your AI agent.
    return Response(ANSWER_XML, media_type="application/xml")


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
