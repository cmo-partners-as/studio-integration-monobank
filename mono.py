#!/usr/bin/env python3
"""mono - command line client for the monobank corporate API (corp-api.monobank.ua).

Reads accounts, balances and statements. It only PREPARES payments: /ext/v1/payment/prepare creates a
payment and sends it for signature to the monobank app. No money moves until a person signs it there.

Token: the company token from web.monobank.ua (Tokens). Set it in the environment: MONO_TOKEN.
Python 3.9 or newer, standard library only.
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

BASE = "https://corp-api.monobank.ua"
# Fixed namespace so the same --ref always gives the same idempotency key.
PAY_NAMESPACE = uuid.UUID("6ba7b811-9dad-11d1-80b4-00c04fd430c8")
CURRENCIES = {"980": "UAH", "840": "USD", "978": "EUR", "985": "PLN", "826": "GBP"}


class ApiError(Exception):
    pass


def die(msg):
    sys.stderr.write("mono: %s\n" % msg)
    sys.exit(1)


def warn(msg):
    sys.stderr.write("mono: %s\n" % msg)


def token_read():
    value = os.environ.get("MONO_TOKEN", "").strip()
    if not value:
        die("MONO_TOKEN is not set. Create a token at web.monobank.ua (Tokens) and export it.")
    return value


def call(method, path, query=None, body=None, extra_headers=None):
    url = BASE + path
    if query:
        clean = {k: v for k, v in query.items() if v is not None}
        if clean:
            url += "?" + urllib.parse.urlencode(clean)
    headers = {"accept": "application/json", "x-token": token_read(), "user-agent": "mono-cli/1.0"}
    if extra_headers:
        headers.update(extra_headers)
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["content-type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            raw = resp.read().decode("utf-8") or "null"
            left = resp.headers.get("x-rate-limit-remaining")
            if left is not None and left.isdigit() and int(left) < 5:
                warn("requests left in the rate limit: %s" % left)
            return json.loads(raw)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        msg = raw
        try:
            msg = json.loads(raw).get("errorDescription", raw)
        except Exception:
            pass
        if e.code == 429:
            wait = e.headers.get("x-rate-Limit-retry-after-seconds")
            msg += " (try again in %s s)" % wait if wait else ""
        raise ApiError("HTTP %s %s - %s" % (e.code, path, msg))
    except urllib.error.URLError as e:
        raise ApiError("network unavailable: %s" % e.reason)


def money(minor, code="980"):
    sign = "-" if minor < 0 else ""
    value = abs(Decimal(minor)) / 100
    return "%s%s %s" % (sign, "{:,.2f}".format(value).replace(",", " "), CURRENCIES.get(str(code), str(code)))


def to_minor(text):
    """'1250.50' -> 125050. Refuses zero, negative and more than two decimals."""
    try:
        d = Decimal(str(text).replace(" ", "").replace(",", "."))
    except InvalidOperation:
        raise ValueError("amount '%s' is not a number" % text)
    if d <= 0:
        raise ValueError("amount must be greater than zero")
    minor = (d * 100).to_integral_value()
    if minor != d * 100:
        raise ValueError("amount '%s' has more than two decimals" % text)
    return int(minor)


def parse_when(text, default_days=None):
    """YYYY-MM-DD, 'YYYY-MM-DD HH:MM', '7d' or 'now' -> unix seconds."""
    if text is None:
        if default_days is None:
            return None
        return int((datetime.now() - timedelta(days=default_days)).timestamp())
    text = text.strip()
    if text == "now":
        return int(time.time())
    m = re.fullmatch(r"(\d+)d", text)
    if m:
        return int((datetime.now() - timedelta(days=int(m.group(1)))).timestamp())
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return int(datetime.strptime(text, fmt).timestamp())
        except ValueError:
            pass
    raise ValueError("cannot read the date '%s' (use YYYY-MM-DD, '30d' or 'now')" % text)


def fmt_ts(sec):
    return datetime.fromtimestamp(sec).strftime("%Y-%m-%d %H:%M") if sec else "-"


def build_payment(sender, to, edrpou, name, amount, dest, ref=None, pay_code=None, info=None):
    """Checks the input and returns (payload, idempotency key). Raises ValueError on bad input."""
    sender, to = sender.upper(), to.upper()
    if not re.fullmatch(r"UA\d{27}", sender):
        raise ValueError("the sender IBAN does not look like a Ukrainian IBAN: %s" % sender)
    if not re.fullmatch(r"UA\d{27}", to):
        raise ValueError("the receiver IBAN does not look like a Ukrainian IBAN: %s" % to)
    if not re.fullmatch(r"\d{8}|\d{10}", edrpou):
        raise ValueError("the receiver tax code must be 8 or 10 digits: %s" % edrpou)
    if not 6 <= len(dest) <= 420:
        raise ValueError("the payment purpose must be 6 to 420 characters")
    payload = {
        "senderIban": sender,
        "receiver": {"iban": to, "edrpou": edrpou, "name": name},
        "destination": dest,
        "amount": to_minor(amount),
        "currency": "980",  # the API takes hryvnia only
    }
    if ref:
        payload["externalReference"] = ref
    if pay_code:
        payload["payCode"] = pay_code
    if info:
        payload["additionalInfo"] = info
    idem = str(uuid.uuid5(PAY_NAMESPACE, "mono-pay:" + ref)) if ref else str(uuid.uuid4())
    return payload, idem


def emit(obj, as_json):
    if as_json:
        print(json.dumps(obj, ensure_ascii=False, indent=2))
        return True
    return False


def cmd_auth(args):
    accounts = call("GET", "/ext/v1/accounts")
    print("The token works. Accounts visible: %d" % len(accounts))


def cmd_accounts(args):
    data = call("GET", "/ext/v1/accounts")
    if emit(data, args.json):
        return
    if not data:
        print("No accounts.")
        return
    for a in data:
        balance = "{:,.2f}".format(Decimal(str(a.get("balance", 0)))).replace(",", " ")
        print("%-32s %14s %s" % (a.get("iban"), balance, CURRENCIES.get(str(a.get("currency")), str(a.get("currency")))))


def cmd_balances(args):
    data = call("GET", "/ext/v1/accounts/%s/balances" % args.iban, query={"dateFrom": args.date_from, "dateTo": args.date_to})
    if emit(data, args.json):
        return
    for b in data:
        balance = "{:,.2f}".format(Decimal(str(b.get("balance", 0)))).replace(",", " ")
        print("%s  %14s  %s" % (b.get("date"), balance, "final" if b.get("isFinal") else "may still change"))


def cmd_statement(args):
    frm = parse_when(args.date_from, default_days=30)
    to = parse_when(args.date_to) or int(time.time())
    data = call("GET", "/ext/v1/statement/%s/%d/%d" % (args.iban, frm, to), query={"limit": args.limit})
    if emit(data, args.json):
        return
    if not data:
        print("No transactions in the period.")
        return
    for t in data:
        flag = "" if t.get("status") == "DONE" else "  [%s]" % t.get("status")
        print("%s  %16s  %-38s %s%s" % (
            fmt_ts(t.get("time")),
            money(t.get("amount", 0), t.get("currencyCode", "980")),
            (t.get("counterName") or "-")[:38],
            (t.get("description") or "")[:60],
            flag))
    print("\n%d transactions. Total: %s" % (len(data), money(sum(t.get("amount", 0) for t in data))))


def cmd_state(args):
    if args.id:
        data = call("GET", "/ext/v1/payment/%s/state" % args.id)
    else:
        data = call("GET", "/ext/v1/payment/state", query={"externalReference": args.ref})
    if emit(data, args.json):
        return
    meaning = {
        "DRAFT": "created, WAITING FOR A SIGNATURE in the monobank app",
        "DECLINED": "declined or cancelled, it will not be processed",
        "IN_STATEMENT": "sent for processing, see the statement",
    }
    st = data.get("state")
    print("%s  -  %s" % (data.get("id"), meaning.get(st, st)))


def cmd_pay(args):
    payload, idem = build_payment(args.sender, args.to, args.edrpou, args.name, args.amount, args.dest, args.ref, args.pay_code, args.info)
    print("Payment for signature")
    print("  from account  %s" % payload["senderIban"])
    print("  receiver      %s (%s)" % (args.name, args.edrpou))
    print("  to account    %s" % payload["receiver"]["iban"])
    print("  amount        %s" % money(payload["amount"]))
    print("  purpose       %s" % args.dest)
    if args.ref:
        print("  reference     %s" % args.ref)
    print("  idempotency   %s" % idem)
    if not args.confirm:
        print("\nThis is a preview. Nothing was sent.")
        print("To create the payment and send it for signature, run the same command with --confirm.")
        return
    data = call("POST", "/ext/v1/payment/prepare", body=payload, extra_headers={"idempotency-key": idem})
    print("\nPayment %s created." % data.get("id"))
    print("It is a DRAFT and waits for a signature in the monobank app. No money moves until a person signs.")
    print("Check it with: python3 mono.py state %s" % data.get("id"))


def main():
    p = argparse.ArgumentParser(prog="mono", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("auth", help="check that the token works")
    a.set_defaults(func=cmd_auth)

    a = sub.add_parser("accounts", help="company accounts and balances")
    a.add_argument("--json", action="store_true")
    a.set_defaults(func=cmd_accounts)

    a = sub.add_parser("balances", help="balance history of an account")
    a.add_argument("iban")
    a.add_argument("--from", dest="date_from", required=True, metavar="YYYY-MM-DD")
    a.add_argument("--to", dest="date_to", required=True, metavar="YYYY-MM-DD")
    a.add_argument("--json", action="store_true")
    a.set_defaults(func=cmd_balances)

    a = sub.add_parser("statement", help="statement of an account")
    a.add_argument("iban")
    a.add_argument("--from", dest="date_from", metavar="YYYY-MM-DD|30d", help="default: 30 days ago")
    a.add_argument("--to", dest="date_to", metavar="YYYY-MM-DD|now")
    a.add_argument("--limit", type=int, default=500, help="1..500, default 500")
    a.add_argument("--json", action="store_true")
    a.set_defaults(func=cmd_statement)

    a = sub.add_parser("state", help="state of a prepared payment")
    a.add_argument("id", nargs="?")
    a.add_argument("--ref")
    a.add_argument("--json", action="store_true")
    a.set_defaults(func=cmd_state)

    a = sub.add_parser("pay", help="prepare a payment and send it for signature")
    a.add_argument("--from", dest="sender", required=True, metavar="IBAN")
    a.add_argument("--to", required=True, metavar="IBAN")
    a.add_argument("--edrpou", required=True, help="receiver tax code, 8 or 10 digits")
    a.add_argument("--name", required=True, help="receiver: company name or full name")
    a.add_argument("--amount", required=True, help="in hryvnia, for example 1250.00")
    a.add_argument("--dest", required=True, help="payment purpose, 6 to 420 characters")
    a.add_argument("--ref", help="your own id, to find the payment in the statement and to make retries safe")
    a.add_argument("--pay-code", help="payment type code, budget payments only")
    a.add_argument("--info", help="extra information, budget payments only")
    a.add_argument("--confirm", action="store_true", help="without it the command only shows the payment")
    a.set_defaults(func=cmd_pay)

    args = p.parse_args()
    if args.cmd == "state" and not args.id and not args.ref:
        die("a payment id or --ref is required")
    try:
        args.func(args)
    except (ApiError, ValueError) as e:
        die(str(e))
    except KeyboardInterrupt:
        die("interrupted")


if __name__ == "__main__":
    main()
