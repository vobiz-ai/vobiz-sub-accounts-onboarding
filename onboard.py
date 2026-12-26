"""Take a customer from signup to their first call, one step at a time."""

import argparse
import os
import re
import secrets
import sys
from datetime import date

from dotenv import load_dotenv

import store
from vobiz import API_URL, Account, VobizError, kyc_passed

BUSINESS_TYPES = [
    "individual", "proprietorship", "private_limited", "llp", "partnership",
    "public_limited", "trust", "society", "huf", "government",
]


def add_slug(email):
    """Make the email unique on Vobiz. Mail to name+slug@ still reaches name@."""
    local, _, domain = email.partition("@")
    if not local or not domain:
        raise VobizError(f"Not an email address: {email}")
    slugged = f"{local}+{secrets.token_hex(4)}"
    if len(slugged) > 64:
        raise VobizError("The part of the email before @ is too long. Vobiz allows 64 characters, including the slug.")
    return f"{slugged}@{domain}"


def e164(number):
    if not re.fullmatch(r"\+[1-9]\d{6,14}", number):
        raise argparse.ArgumentTypeError("use the full number with + and country code, such as +91XXXXXXXXXX")
    return number


def confirm(question):
    try:
        return input(f"{question} Type yes to continue: ").strip().lower() == "yes"
    except EOFError:
        return False


class Onboarding:
    def __init__(self, auth_id, auth_token, public_url, api_url=API_URL):
        self.main = Account(auth_id, auth_token, api_url)
        self.public_url = public_url
        self.api_url = api_url
        self.customers = store.load()

    def customer(self, key):
        if key not in self.customers:
            raise VobizError(f"No customer called '{key}' in {store.PATH}. Run the create step first.")
        return self.customers[key]

    def sub_account(self, key):
        customer = self.customer(key)
        return Account(customer["auth_id"], customer["auth_token"], self.api_url)

    def create(self, args):
        if args.customer in self.customers:
            raise VobizError(f"'{args.customer}' already has a sub-account.")
        email = add_slug(args.email)
        store.save(self.customers)  # Check that saving works: the Auth Token is shown only once.
        created = self.main.create_sub_account(args.name, email, args.business_type)
        credentials = created["auth_credentials"]
        self.customers[args.customer] = {
            "name": args.name,
            "email": email,
            "auth_id": credentials["auth_id"],
            "auth_token": credentials["auth_token"],
        }
        store.save(self.customers)
        print(f"Created sub-account {credentials['auth_id']} for {args.name}.")

    def kyc(self, args):
        customer = self.customer(args.customer)
        session = self.main.create_kyc_session(
            customer["auth_id"], f"{self.public_url}/kyc-done", f"{self.public_url}/kyc-webhook"
        )
        print(f"Send your customer to this link before {session['expires_at']}:\n{session['widget_url']}")

    def status(self, args):
        sub_auth_id = self.customer(args.customer)["auth_id"]
        status = self.main.get_kyc_status(sub_auth_id)
        print(f"KYC: {status.get('kyc_status')}")
        for document in ("pan", "aadhaar", "gst", "cin"):
            if status.get(f"{document}_status"):
                print(f"  {document}: {status[f'{document}_status']}")
        print("Calls: allowed" if kyc_passed(self.main, sub_auth_id) else "Calls: blocked until KYC is verified")

    def numbers(self, args):
        items = self.sub_account(args.customer).list_inventory(args.country, args.search)
        if not items:
            print("No numbers match.")
        for item in items:
            print(f"{item['e164']}  setup {item['setup_fee']}, monthly {item['monthly_fee']} {item['currency']}")

    def buy(self, args):
        customer, account = self.customer(args.customer), self.sub_account(args.customer)
        if customer.get("number"):
            raise VobizError(f"{customer['name']} already has {customer['number']}.")
        matches = account.list_inventory(search=args.number.lstrip("+"))
        item = next((i for i in matches if i["e164"] == args.number), None)
        if not item:
            raise VobizError(f"{args.number} isn't for sale. Pick one from the numbers step.")
        months = item.get("minimum_commitment_months") or 0
        print(f"{args.number}: setup fee {item['setup_fee']}, monthly fee {item['monthly_fee']} {item['currency']}.")
        if months:
            print(f"Minimum commitment: {months} months.")
        if not confirm("Both fees are charged to your main account now."):
            print("Nothing was bought.")
            return
        account.buy_number(args.number)
        customer["number"] = args.number
        store.save(self.customers)
        print(f"Bought {args.number}. Wait about 2 minutes before you call from it.")

    def connect(self, args):
        customer, account = self.customer(args.customer), self.sub_account(args.customer)
        if not customer.get("number"):
            raise VobizError("Buy a number first.")
        if not customer.get("app_id"):
            app = account.create_application(f"{customer['name']} - voice", f"{self.public_url}/answer")
            customer["app_id"] = app["app_id"]
            store.save(self.customers)
        account.attach_number(customer["number"], customer["app_id"])
        print(f"Calls to {customer['number']} now go to application {customer['app_id']}.")

    def call(self, args):
        customer = self.customer(args.customer)
        if not customer.get("number"):
            raise VobizError("Buy a number first.")
        if not kyc_passed(self.main, customer["auth_id"]):
            raise VobizError("KYC isn't verified yet, so this customer can't place calls.")
        if not confirm(f"This places a real, billed call from {customer['number']} to {args.to}."):
            print("No call was placed.")
            return
        call = self.sub_account(args.customer).make_call(customer["number"], args.to, f"{self.public_url}/answer")
        print(f"Call queued. Call UUID: {call['request_uuid']}")

    def usage(self, args):
        cdrs = self.sub_account(args.customer).get_usage(args.start, args.end)
        summary = cdrs["summary"]
        currency = cdrs["data"][0]["currency"] if cdrs["data"] else ""
        print(f"Calls: {summary['totalCalls']}")
        print(f"Billable seconds: {summary['total_billable_seconds']}")
        print(f"Cost to you: {summary['total_cost']} {currency}".rstrip())


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    steps = parser.add_subparsers(dest="step", required=True)

    def step(name, help):
        command = steps.add_parser(name, help=help)
        command.add_argument("customer", help="your own ID for the customer, such as cust-001")
        return command

    create = step("create", "create the customer's sub-account")
    create.add_argument("--name", required=True)
    create.add_argument("--email", required=True)
    create.add_argument("--business-type", choices=BUSINESS_TYPES, default="individual")
    step("kyc", "get a KYC link for the customer")
    step("status", "check KYC")
    numbers = step("numbers", "list numbers for sale")
    numbers.add_argument("--country", default="IN")
    numbers.add_argument("--search", help="digits to look for")
    step("buy", "buy a number (charged)").add_argument("number", type=e164)
    step("connect", "send calls on the number to your server")
    step("call", "place a call (charged)").add_argument("to", type=e164)
    usage = step("usage", "show the customer's calls and cost")
    usage.add_argument("--start", type=date.fromisoformat, default=date.today().replace(day=1), help="YYYY-MM-DD")
    usage.add_argument("--end", type=date.fromisoformat, default=date.today(), help="YYYY-MM-DD")
    return parser.parse_args(argv)


def main(argv=None, api_url=API_URL):
    args = parse_args(argv)
    load_dotenv()
    public_url = os.getenv("PUBLIC_URL", "").rstrip("/")
    missing = [name for name in ("VOBIZ_AUTH_ID", "VOBIZ_AUTH_TOKEN", "PUBLIC_URL") if not os.getenv(name)]
    if missing:
        sys.exit(f"Set {', '.join(missing)} in .env.")
    if not public_url.startswith("https://"):
        sys.exit("PUBLIC_URL must start with https://.")
    try:
        onboarding = Onboarding(os.environ["VOBIZ_AUTH_ID"], os.environ["VOBIZ_AUTH_TOKEN"], public_url, api_url)
        getattr(onboarding, args.step)(args)
    except VobizError as error:
        sys.exit(f"Error: {error}")


if __name__ == "__main__":
    main()
