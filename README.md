# Customer onboarding with sub-accounts

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg)](https://www.python.org/)
[![Vobiz docs](https://img.shields.io/badge/Vobiz-docs-E83C00.svg)](https://www.vobiz.ai/docs/guides/onboard-customers-with-sub-accounts)

Give each customer of your platform their own Vobiz sub-account, verified identity (KYC) and phone number, then place calls and track costs for them.

**Built with:** Python, the Vobiz REST API, FastAPI

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/how-it-works-dark.svg">
  <img src="./assets/how-it-works-light.svg" alt="Your platform creates a sub-account and a KYC session on Vobiz, your customer completes KYC in the widget, and then calls run in the customer's sub-account.">
</picture>

1. Your customer signs up and asks for a number.
2. Your platform creates a sub-account for them and starts a KYC session.
3. The customer opens the KYC link and verifies their identity.
4. Vobiz tells your webhook the result. Your platform then buys a number, connects it and places calls.

Two sets of credentials are used:

| Credentials | Used for |
|---|---|
| Your main account (`MA_`) | Creating the sub-account and running KYC |
| The customer's sub-account (`SA_`) | Their numbers, applications, calls and call records |

Your main account pays for everything.

## Before you start

- Python 3.9 or newer.
- A Vobiz account with enough balance for a number and a test call.
- A customer who can complete KYC. An individual needs PAN and Aadhaar; a company needs PAN and GST or CIN.
- A public HTTPS address for the server. Locally, use a tunnel such as [ngrok](https://ngrok.com).

> [!WARNING]
> `buy` and `call` charge your main account. Both show you what will happen and wait for you to type `yes`.

## Run it

### 1. Clone the repo

```bash
git clone https://github.com/vobiz-ai/vobiz-sub-accounts-onboarding.git
cd vobiz-sub-accounts-onboarding
```

### 2. Install the dependencies

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 3. Start a tunnel

In a second terminal:

```bash
ngrok http 8000
```

Copy the `https://` address it shows.

### 4. Configure

```bash
cp .env.example .env
```

Fill in `.env` with the values under [Configuration](#configuration). Your Auth ID and Auth Token are on the [Vobiz Console](https://console.vobiz.ai) dashboard.

### 5. Start the server

In a third terminal, from the same folder:

```bash
source venv/bin/activate
python server.py
```

### 6. Create the customer and verify them

`cust-001` is your own ID for the customer. Use any name you like.

```bash
python onboard.py create cust-001 --name "Customer Name" --email customer@example.com
python onboard.py kyc cust-001
```

Open the link it prints and complete KYC. The server prints each update, such as `kyc.completed for SA_XXXXXXXX`. Then check the result:

```bash
python onboard.py status cust-001
```

Continue when it says `Calls: allowed`.

### 7. Give them a number

```bash
python onboard.py numbers cust-001
python onboard.py buy cust-001 +91XXXXXXXXXX
python onboard.py connect cust-001
```

Wait about 2 minutes after you buy, so the number can register.

### 8. Test it

```bash
python onboard.py call cust-001 +91XXXXXXXXXX
```

Your phone rings and you hear "This number is set up and working." You can also dial the customer's number to hear the same message. Then see what it cost:

```bash
python onboard.py usage cust-001
```

## Commands

| Command | What it does | Charged |
|---|---|---|
| `create` | Creates the sub-account and saves its credentials to `customers.json` | No |
| `kyc` | Prints a KYC link for the customer | No |
| `status` | Shows KYC progress and whether calls are allowed | No |
| `numbers` | Lists numbers for sale, with their fees. Filter with `--country` and `--search` | No |
| `buy` | Buys a number for the customer | **Yes** |
| `connect` | Creates an application and sends calls on the number to your server | No |
| `call` | Places a call from the customer's number | **Yes** |
| `usage` | Shows the customer's calls and cost. Set dates with `--start` and `--end` | No |

For a company, set the type when you create it, for example `--business-type private_limited`.

## Configuration

| Variable | Required | Default | Description |
|---|---|---|---|
| `VOBIZ_AUTH_ID` | Yes | | Your main account's Auth ID. It starts with `MA_`. |
| `VOBIZ_AUTH_TOKEN` | Yes | | Your main account's Auth Token. |
| `PUBLIC_URL` | Yes | | Public HTTPS address of `server.py`, without a path. |
| `PORT` | No | `8000` | Port `server.py` listens on. |

## Endpoints

| Method | Path | Description |
|---|---|---|
| POST | `/kyc-webhook` | Receives KYC updates and checks their signature. |
| GET | `/kyc-done` | The page the customer sees after KYC. |
| POST | `/answer` | Returns the VobizXML for the customer's calls. Replace it with your own call flow. |

## Why each email gets a slug

An email address can hold only one Vobiz sub-account, and your customer may already have one. `create` therefore turns `customer@example.com` into something like `customer+1f8a3c9d@example.com`. Most mail services deliver it to the same inbox.

## Run the tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests run every step against a fake Vobiz API on your computer. They need no account, buy nothing and place no calls.

## Troubleshooting

| Problem | Likely cause | Fix |
|---|---|---|
| `returned 401` | The Auth ID or Auth Token is wrong | Copy both again from the console. The Auth Token isn't your login password. |
| No KYC updates in the server terminal | The tunnel address changed after you made the KYC link | Update `PUBLIC_URL` and run `kyc` again. `status` works without the webhook. |
| `/kyc-webhook` returns 401 | The server has a different Auth Token from the one that signed the update | Set the main account's `VOBIZ_AUTH_TOKEN` in `.env` and restart the server. |
| `KYC isn't verified yet` | A document is missing or failed | Run `status` to see which one, then `kyc` for a new link. |
| `buy` returns a 500 error | The main account's balance doesn't cover the setup and monthly fees | Add funds, then try again. |
| `No answer from Vobiz` during `buy` or `call` | The connection dropped, and the request may have gone through | Check in the console before you try again, so you don't pay twice. |
| `From number not owned by account` | The number was bought in the last couple of minutes | Wait 2 minutes and try again. |

## Before you go to production

- **Protect the customers' Auth Tokens.** `customers.json` stores them as plain text, readable only by you. Use your database and encrypt them. Vobiz shows each token only once.
- **Check that calls to `/answer` come from Vobiz.** It accepts any request. [Validate the callback signature](https://www.vobiz.ai/docs/concepts/validating-callbacks).
- **Limit each customer's calls.** All sub-accounts share your main account's calls-per-second and concurrent call limits, so one busy customer can block the others.
- **Keep each customer's balance yourself.** Vobiz charges your main account and doesn't track credit per customer. Use `usage` data and your own prices.
- **Re-check KYC when a customer signs in,** in case a webhook was missed.

## Learn more

- [Onboard customers with sub-accounts](https://www.vobiz.ai/docs/guides/onboard-customers-with-sub-accounts)
- [Sub-account onboarding, request by request](https://www.vobiz.ai/docs/sub-accounts/onboarding-flow)
- [Sub-account KYC](https://www.vobiz.ai/docs/sub-accounts/kyc/overview)

## Support

- **A problem with this example:** [open an issue](https://github.com/vobiz-ai/vobiz-sub-accounts-onboarding/issues).
- **Your account, your numbers or a live call:** in the [Vobiz Console](https://console.vobiz.ai), click **Support** > **Submit a Ticket**. Include the call UUID and the time of the call. Never share your Auth Token.
- **Platform status:** [status.vobiz.ai](https://status.vobiz.ai)

## License

[MIT](./LICENSE) © Vobiz
