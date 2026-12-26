"""A small client for the Vobiz API calls used to onboard a customer."""

from urllib.parse import quote

import requests

API_URL = "https://api.vobiz.ai/api/v1"


class VobizError(Exception):
    pass


class Account:
    """One set of Vobiz credentials: your main account (MA_) or a customer's sub-account (SA_)."""

    def __init__(self, auth_id, auth_token, api_url=API_URL):
        self.auth_id = auth_id
        self.api_url = api_url
        self.session = requests.Session()
        self.session.headers.update({"X-Auth-ID": auth_id, "X-Auth-Token": auth_token})

    def _request(self, method, path, **kwargs):
        try:
            response = self.session.request(method, f"{self.api_url}{path}", timeout=30, **kwargs)
        except requests.RequestException as error:
            hint = ""
            if method == "POST":
                hint = " The request may still have gone through, so check in the console before you try again."
            raise VobizError(f"No answer from Vobiz ({type(error).__name__}).{hint}") from error
        if not response.ok:
            raise VobizError(f"{method} {path} returned {response.status_code}: {response.text[:300]}")
        return response.json()

    # The letter case in these paths matters: /accounts/ and /sub-accounts/ manage
    # sub-accounts, and /Account/ is for numbers, applications, calls and CDRs.

    # With your main account's credentials

    def create_sub_account(self, name, email, business_type):
        return self._request("POST", f"/accounts/{self.auth_id}/sub-accounts/", json={
            "name": name,
            "email": email,
            "kyc_mode": "customer_use",
            "business_type": business_type,
        })

    def get_sub_account(self, sub_auth_id):
        return self._request("GET", f"/accounts/{self.auth_id}/sub-accounts/{sub_auth_id}")

    def create_kyc_session(self, sub_auth_id, redirect_url, webhook_url):
        return self._request("POST", f"/sub-accounts/{sub_auth_id}/kyc-sessions", json={
            "account_auth_id": sub_auth_id,
            "flow_type": "redirect",
            "redirect_url": redirect_url,
            "webhook_url": webhook_url,
        })

    def get_kyc_status(self, sub_auth_id):
        return self._request("GET", f"/sub-accounts/{sub_auth_id}/kyc/status")

    # With the sub-account's credentials

    def list_inventory(self, country=None, search=None):
        params = {"country": country, "search": search, "per_page": 10}
        return self._request("GET", f"/Account/{self.auth_id}/inventory/numbers", params=params)["items"]

    def buy_number(self, number):
        return self._request("POST", f"/Account/{self.auth_id}/numbers/purchase-from-inventory", json={"e164": number})

    def create_application(self, name, answer_url):
        return self._request("POST", f"/Account/{self.auth_id}/Application/", json={
            "app_name": name,
            "answer_url": answer_url,
            "answer_method": "POST",
        })

    def attach_number(self, number, app_id):
        path = f"/Account/{self.auth_id}/numbers/{quote(number, safe='')}/application"
        return self._request("POST", path, json={"application_id": app_id})

    def make_call(self, from_number, to_number, answer_url):
        return self._request("POST", f"/Account/{self.auth_id}/Call/", json={
            "from": from_number.lstrip("+"),
            "to": to_number.lstrip("+"),
            "answer_url": answer_url,
            "answer_method": "POST",
        })

    def get_usage(self, start_date, end_date):
        params = {"start_date": start_date, "end_date": end_date, "per_page": 1}
        return self._request("GET", f"/Account/{self.auth_id}/cdr", params=params)


def kyc_passed(main_account, sub_auth_id):
    """True once KYC is verified, unless the sub-account still says its calls are blocked."""
    status = main_account.get_kyc_status(sub_auth_id)
    if status.get("kyc_status") != "verified":
        return False
    return main_account.get_sub_account(sub_auth_id).get("kyc_calls_blocked", False) is False
