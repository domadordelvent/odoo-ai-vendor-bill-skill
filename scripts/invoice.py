import json
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "assets/invoice.schema.json").read_text(encoding="utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA)
CENT = Decimal("0.01")


class SkillError(Exception):
    pass


def strict_json(value):
    def pairs(items):
        result = {}
        for key, item in items:
            if key in result:
                raise ValueError
            result[key] = item
        return result

    def reject_constant(_):
        raise ValueError

    try:
        return json.loads(value, object_pairs_hook=pairs, parse_constant=reject_constant)
    except (ValueError, RecursionError) as exc:
        raise SkillError("Invalid JSON.") from exc


def validate(invoice):
    error = next(VALIDATOR.iter_errors(invoice), None)
    if error is not None:
        # Only known schema paths are reported. Values and unknown keys stay private.
        path = ".".join(map(str, error.absolute_path)) or "invoice"
        raise SkillError(f"Invoice schema validation failed at {path} ({error.validator}).")

    issues = []
    for field in ("vendor_name", "vendor_vat", "invoice_number", "invoice_date",
                  "currency", "base_amount", "tax_amount", "total_amount"):
        value = invoice[field]
        if value is None or (isinstance(value, str) and not value.strip()):
            issues.append(f"Missing {field}.")
    if invoice["invoice_date"]:
        try:
            date.fromisoformat(invoice["invoice_date"])
        except ValueError:
            issues.append("Invalid invoice date.")
    if not invoice["lines"]:
        issues.append("Missing invoice lines.")

    bases = {}
    bases_per_line = []
    taxes_per_line = []
    for index, line in enumerate(invoice["lines"], 1):
        if not line["description"].strip():
            issues.append(f"Missing description on line {index}.")
        if any(line[key] is None for key in ("quantity", "unit_price", "tax_rate")):
            issues.append(f"Missing quantity, unit price or tax rate on line {index}.")
            continue
        base = dec(line["quantity"]) * dec(line["unit_price"])
        rate = dec(line["tax_rate"])
        bases[rate] = bases.get(rate, Decimal(0)) + base
        bases_per_line.append(money(base))
        taxes_per_line.append(money(base * rate / 100))

    base, tax, total = (dec(invoice[key]) if invoice[key] is not None else None
                        for key in ("base_amount", "tax_amount", "total_amount"))
    for name, amount in (("base_amount", base), ("tax_amount", tax), ("total_amount", total)):
        if amount is not None and amount != money(amount):
            issues.append(f"{name} must use at most two decimal places.")
    if None not in (base, tax, total) and base + tax != total:
        issues.append("Base plus tax does not equal total.")
    if bases and len(bases_per_line) == len(invoice["lines"]):
        grouped_base = money(sum(bases.values()))
        grouped_tax = sum(money(value * rate / 100) for rate, value in bases.items())
        if base is not None and base not in (sum(bases_per_line), grouped_base):
            issues.append("Line bases do not match the invoice base.")
        if tax is not None and tax not in (sum(taxes_per_line), grouped_tax):
            issues.append("Calculated taxes do not match the invoice tax.")
    return issues


def dec(value):
    return Decimal(str(value))


def money(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)
