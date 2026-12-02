import hashlib
import http.client
import json
import os
import re
import xmlrpc.client as rpc
from urllib.parse import urlsplit

from invoice import SkillError, dec, validate


class TimeoutTransport:
    def make_connection(self, host):
        connection = super().make_connection(host)
        connection.timeout = 20
        return connection

    def request(self, *args, **kwargs):
        # The standard transport retries on some disconnects, including writes.
        return self.single_request(*args, **kwargs)


class HttpTransport(TimeoutTransport, rpc.Transport):
    pass


class HttpsTransport(TimeoutTransport, rpc.SafeTransport):
    pass


def normalized_vat(vat):
    return re.sub(r"[^A-Z0-9]", "", vat.upper())


def record_id(value, label):
    if type(value) is not int or not 1 <= value <= 2147483647:
        raise SkillError(f"Configure a positive integer ID for {label}.")
    return value


class Odoo:
    def __init__(self, config, company_id):
        self.url = config["url"].rstrip("/")
        target = urlsplit(self.url)
        is_local = target.hostname in ("localhost", "127.0.0.1", "::1")
        if (not target.hostname or target.username is not None or target.query or target.fragment
                or target.path or (target.scheme != "https" and not (is_local and target.scheme == "http"))):
            raise SkillError("Odoo requires HTTPS, or HTTP on loopback.")
        self.db = config["database"]
        self.key = os.environ.get("ODOO_API_KEY")
        if not self.key:
            raise SkillError("Set ODOO_API_KEY in the local environment.")
        transport = HttpsTransport if target.scheme == "https" else HttpTransport
        common = rpc.ServerProxy(f"{self.url}/xmlrpc/2/common", transport=transport())
        self.models = rpc.ServerProxy(f"{self.url}/xmlrpc/2/object", transport=transport())
        try:
            version = common.version()
        except (rpc.Error, OSError, http.client.HTTPException) as exc:
            raise SkillError("Could not connect to the Odoo XML-RPC endpoint. Check the URL and service.") from exc
        if version["server_version_info"][0] != 18:
            raise SkillError("The Odoo connector supports version 18.")
        try:
            self.uid = common.authenticate(self.db, config["user"], self.key, {})
        except rpc.Fault as exc:
            raise SkillError("Odoo rejected authentication. Check the database, user and API key.") from exc
        except (rpc.Error, OSError, http.client.HTTPException) as exc:
            raise SkillError("Odoo connection failed during authentication. Check the service and URL.") from exc
        if not self.uid:
            raise SkillError("Odoo authentication failed. Check the database, user and API key.")
        self.company_id = company_id

    def call(self, model, method, args, **options):
        options["context"] = {"allowed_company_ids": [self.company_id], "active_test": True}
        try:
            return self.models.execute_kw(self.db, self.uid, self.key, model, method, args, options)
        except rpc.Fault as exc:
            raise SkillError(f"Odoo rejected {model}.{method}. Check access and accounting settings.") from exc
        except (rpc.Error, OSError, http.client.HTTPException) as exc:
            if method == "create":
                raise SkillError("Odoo write outcome is unknown. Check the supplier reference in Odoo before retrying.") from exc
            raise SkillError(f"Odoo connection failed during {model}.{method}.") from exc

    def search(self, model, domain, fields, limit=2):
        return self.call(model, "search_read", [domain], fields=fields, limit=limit)

    def one(self, model, domain, fields, label):
        rows = self.search(model, domain, fields)
        if len(rows) != 1:
            raise SkillError(f"Expected exactly one accessible {label}.")
        return rows[0]

    def duplicate(self, partner, reference):
        return bool(self.search("account.move", [
            ["company_id", "=", self.company_id],
            ["commercial_partner_id", "=", partner],
            ["move_type", "in", ["in_invoice", "in_refund"]],
            ["state", "!=", "cancel"],
            ["ref", "=ilike", escape_pattern(reference)],
        ], ["id"], limit=1))


def escape_pattern(value):
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def tax_rate_key(rate):
    return format(rate.normalize(), "f")


def plan_invoice(invoice, config, connect=Odoo):
    issues = validate(invoice)
    if issues:
        raise SkillError("Invoice needs review. " + " ".join(issues))

    settings = config["accounting"]
    company_id = record_id(settings["company_id"], "company_id")
    journal_id = record_id(settings["journal_id"], "journal_id")
    account_id = record_id(settings["expense_account_id"], "expense_account_id")
    odoo = connect(config["odoo"], company_id)
    company = odoo.one("res.company", [["id", "=", company_id]], ["name", "currency_id"], "company")
    currency = odoo.one("res.currency", [["id", "=", company["currency_id"][0]]],
                        ["name", "rounding"], "company currency")
    if currency["name"] != invoice["currency"] or dec(currency["rounding"]) != dec("0.01"):
        raise SkillError("The invoice must use the company currency with cent rounding.")
    partner = find_partner(odoo, invoice, company_id)
    reference = invoice["invoice_number"].strip()
    if odoo.duplicate(partner["id"], reference):
        raise SkillError("Possible duplicate vendor bill. Review the supplier reference in Odoo.")
    journal = odoo.one("account.journal", [["id", "=", journal_id], ["type", "=", "purchase"],
                       ["company_id", "=", company_id]], ["name", "currency_id"], "purchase journal")
    if journal["currency_id"] and journal["currency_id"][0] != currency["id"]:
        raise SkillError("Journal currency differs from the invoice currency.")
    account = odoo.one("account.account", [["id", "=", account_id], ["deprecated", "=", False],
                       ["company_ids", "in", [company_id]],
                       ["account_type", "in", ["expense", "expense_direct_cost", "expense_depreciation"]]],
                       ["name", "code", "currency_id"], "expense account")
    if account["currency_id"] and account["currency_id"][0] != currency["id"]:
        raise SkillError("Expense account currency differs from the invoice currency.")

    taxes = resolve_taxes(odoo, settings["purchase_taxes"], invoice["lines"], company_id)
    lines = []
    for line in invoice["lines"]:
        tax = taxes[dec(line["tax_rate"])]
        lines.append([0, 0, {
            "name": line["description"], "quantity": line["quantity"], "price_unit": line["unit_price"],
            "account_id": account_id, "tax_ids": [[6, 0, [tax["id"]] if tax else []]],
        }])
    payload = {
        "move_type": "in_invoice", "company_id": company_id, "journal_id": journal_id,
        "partner_id": partner["id"], "currency_id": currency["id"],
        "invoice_date": invoice["invoice_date"], "ref": reference, "invoice_line_ids": lines,
    }
    preview = {
        "odoo_url": odoo.url, "database": odoo.db, "company": company["name"],
        "supplier": partner["name"], "journal": journal["name"], "expense_account": account,
        "taxes": {tax_rate_key(rate): tax for rate, tax in taxes.items()}, "invoice": invoice,
    }
    confirmation = hashlib.sha256(json.dumps(
        [preview, payload], sort_keys=True, ensure_ascii=False, allow_nan=False,
    ).encode()).hexdigest()
    return odoo, payload, {**preview, "confirmation": confirmation}


def find_partner(odoo, invoice, company_id):
    vat = normalized_vat(invoice["vendor_vat"])
    if not vat:
        raise SkillError("Vendor VAT is empty after normalization.")
    pattern = "%" + "%".join(vat) + "%"
    rows = odoo.search("res.partner", [
        ["vat", "=ilike", pattern],
        "|", ["is_company", "=", True], ["parent_id", "=", False],
        "|", ["company_id", "=", False], ["company_id", "=", company_id],
    ], ["name", "vat"], limit=101)
    matches = [row for row in rows if normalized_vat(row["vat"]) == vat]
    if len(rows) >= 101:
        raise SkillError("Too many candidate suppliers to safely verify the invoice VAT. Review the supplier records in Odoo.")
    if not matches:
        raise SkillError("No accessible commercial supplier matches the invoice VAT. Check the supplier VAT and company in Odoo.")
    if len(matches) > 1:
        raise SkillError("Multiple commercial suppliers match the invoice VAT. Resolve the duplicate supplier records in Odoo.")
    return matches[0]


def resolve_taxes(odoo, mapping, lines, company_id):
    taxes = {}
    for rate in sorted({dec(line["tax_rate"]) for line in lines}):
        key = tax_rate_key(rate)
        tax_id = mapping.get(key)
        if key == "0" and type(tax_id) is int and tax_id == 0:
            taxes[rate] = None
            continue
        tax = odoo.one("account.tax", [
            ["id", "=", record_id(tax_id, f"purchase_taxes.{key}")],
            ["company_id", "=", company_id], ["type_tax_use", "=", "purchase"],
            ["amount_type", "=", "percent"], ["price_include", "=", False],
            ["include_base_amount", "=", False],
        ], ["name", "amount"], f"tax for rate {key}")
        if dec(tax["amount"]) != rate:
            raise SkillError(f"The configured Odoo tax does not have rate {key}.")
        taxes[rate] = tax
    return taxes


def create_draft(invoice, config, confirmation, connect=Odoo):
    odoo, payload, preview = plan_invoice(invoice, config, connect)
    if confirmation != preview["confirmation"]:
        raise SkillError("Confirmation differs from the current preview. Preview again.")
    if odoo.duplicate(payload["partner_id"], payload["ref"]):
        raise SkillError("Possible duplicate vendor bill. Review Odoo before retrying.")
    move_id = odoo.call("account.move", "create", [payload])
    fields = ["state", "amount_untaxed", "amount_tax", "amount_total"]
    try:
        bill = odoo.call("account.move", "read", [[move_id]], fields=fields)[0]
    except (SkillError, IndexError):
        return {"status": "created_needs_review", "id": move_id,
                "issues": ["Could not verify the saved draft. Open it in Odoo before retrying."]}
    matches = all(dec(bill[actual]) == dec(invoice[expected]) for actual, expected in
                  zip(fields[1:], ("base_amount", "tax_amount", "total_amount")))
    return {
        "status": "created" if matches and bill["state"] == "draft" else "created_needs_review",
        "id": move_id, "url": f"{odoo.url}/odoo/account.move/{move_id}", "odoo": bill,
    }
