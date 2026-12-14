# monobank corporate API: accounts, statements and payments for signing

A small Python command line client for the monobank corporate API. It reads accounts, balances and statements. It only **prepares** payments: the payment goes to the monobank app, and no money moves until a person signs it there.
Python 3.9 or newer, standard library only.

Built by CMO Partners for its own accounting.

## When to use it

- You run a Ukrainian business account at monobank and want statements in your own tools.
- You want payments created by a script or an AI agent, with a human signature as the last step.

## What is in it

| File | What it does |
|---|---|
| `mono.py` | The client and command line: `auth`, `accounts`, `balances`, `statement`, `state`, `pay`. |
| `test/test_mono.py` | Tests for amounts, payment checks and idempotency. |

## Setup

1. In web.monobank.ua open Tokens and create a company token (web.monobank.ua/?modal=tokens).
2. Copy `.env.example` to `.env` and paste the token.

## Run it

```
export $(grep -v '^#' .env | xargs)
python3 mono.py auth
python3 mono.py accounts
python3 mono.py statement <IBAN> --from 30d
python3 mono.py pay --from <your IBAN> --to <receiver IBAN> --edrpou 12345678 \
  --name "Receiver LLC" --amount 1250.00 --dest "Payment under invoice 17" --ref invoice-17
```

`pay` only shows the payment. Add `--confirm` to create it. It then has state `DRAFT` and waits in the monobank app. Check it with `python3 mono.py state <id>`. An IBAN looks like `UA` followed by 27 digits. Run the tests with `python3 -m unittest discover -s test`.

## How the safety works

`/ext/v1/payment/prepare` creates the payment in state `DRAFT`. Money leaves only after a signer approves it in the monobank app. Reference-based idempotency: with `--ref`, the idempotency key is derived from it, so running the same command twice never makes two payments. Only hryvnia payments are supported by the API.

## Deploy on CMO Studio

This is a tool and a library, not a web app, so there is no one-click template. See https://studio.cmopartners.co/templates/ for what is deployable. To use it from an app on CMO Studio, copy the functions you need from `mono.py`. An AI agent connected to your CMO Studio can do that and set the token.

## For AI agents

- **Adapt:** `build_payment` and `cmd_pay` in `mono.py` if payments come from your own data, for example unpaid invoices in your database. Keep the human signature step.
- **Variables to set** with `request_env_values` in CMO Studio: `MONO_TOKEN` (secret). Never ask for it in chat. The paying account (`--from`) is an argument, not a setting: pass it from your own data.
- **Pitfalls:**
  - Always derive `--ref` from your own invoice or order id, so a retry cannot create a second payment.
  - Do not add anything that tries to sign payments. The signature in the app is the control.
  - Statements return at most 500 rows per request and the API has a rate limit. The client warns when few requests are left.
  - Statement amounts are in kopiyky (minor units).
  - Receiver tax code is 8 digits for companies and 10 for individuals.
  - Never commit the token.

## License

MIT, CMO Partners AS.
