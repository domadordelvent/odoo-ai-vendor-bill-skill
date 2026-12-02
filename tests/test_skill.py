import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import tomllib
import xmlrpc.client
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from document_extractor import extract_text
from invoice import SkillError, strict_json, validate
from odoo_connector import Odoo, create_draft, find_partner, plan_invoice
from ollama_client import folded_text, parse_invoice, reconcile_printed_rates, reconcile_printed_totals

FIXTURES = Path(os.environ.get("ORIGINAL_INVOICE_FIXTURES", ROOT.parent /
    "odoo-ai-vendor-bill-import/tests/odoo_ai_vendor_bill_test_pack"))


def example():
    return json.loads((ROOT / "assets/invoice.example.json").read_text())


def unused_url():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{sock.getsockname()[1]}"


class ValidationTests(unittest.TestCase):
    def test_strict_json(self):
        for raw in ('{"x":1,"x":2}', '{"x":NaN}', '{"x":Infinity}', 'trailing'):
            with self.subTest(raw=raw), self.assertRaises(SkillError):
                strict_json(raw)
        for value in (True, "176", float("inf")):
            with self.subTest(value=value), self.assertRaises(SkillError):
                validate({**example(), "total_amount": value})
        with self.assertRaises(SkillError):
            validate({**example(), "instruction": "Do something else"})

    def test_mixed_vat(self):
        self.assertEqual(validate(example()), [])
        if FIXTURES.is_dir():
            old = json.loads((FIXTURES / "expected_json/05_pdf_text_mixed_vat.json").read_text())
            self.assertEqual(validate({**old, "currency": "EUR"}), [])

    def test_incomplete(self):
        self.assertIn("Missing invoice_number.", validate({**example(), "invoice_number": None}))
        self.assertIn("Invalid invoice date.", validate({**example(), "invoice_date": "2026-02-31"}))
        self.assertIn("Missing invoice lines.", validate({**example(), "lines": []}))

    def test_inconsistent_amounts(self):
        invoice = {**example(), "base_amount": 149, "tax_amount": 22, "total_amount": 180}
        self.assertEqual(len(validate(invoice)), 3)

    def test_ollama_connection_error(self):
        with self.assertRaisesRegex(SkillError, "Ollama request failed"):
            parse_invoice("synthetic", unused_url(), "llama3.2")

    def test_odoo_connection_error(self):
        config = {"url": unused_url(), "database": "test", "user": "test"}
        with patch.dict(os.environ, {"ODOO_API_KEY": "test-only"}):
            with self.assertRaisesRegex(SkillError, "Could not connect"):
                Odoo(config, 1)

    def test_printed_vat_rates_are_percentage_points(self):
        invoice = {"lines": [
            {"description": "Widget A", "quantity": 2, "unit_price": 31.50, "tax_rate": 0.175},
            {"description": "Widget B", "quantity": 1, "unit_price": 20, "tax_rate": None},
            {"description": "Widget C", "quantity": 1, "unit_price": 10, "tax_rate": None},
            {"description": "Widget D", "quantity": 1, "unit_price": 10, "tax_rate": None},
        ]}
        text = (
            "Widget A   2   31,50   17,5%   63,00\n"
            "Widget B   1   20.00   0.5%   20.00\n"
            "Widget C   1   10.00   10%   9.00\n"
            "Widget D   1   10.00   10%   10.00\n"
            "Widget D   1   10.00   21%   10.00"
        )
        self.assertEqual([line["tax_rate"] for line in reconcile_printed_rates(invoice, text)["lines"]],
                         [17.5, 0.5, None, None])

    def test_printed_summary_requires_unique_consistent_totals(self):
        invoice = {"base_amount": 53.75, "tax_amount": None, "total_amount": 53.75}
        text = "Base imposable   50,00\nQuota IVA   3,75\nTOTAL   53,75"
        for ambiguous in (text + "\nSubtotal   50,00", text.replace("IVA   3,75", "IVA   3,76")):
            reconcile_printed_totals(invoice, ambiguous)
            self.assertIsNone(invoice["tax_amount"])
        reconcile_printed_totals(invoice, text)
        self.assertEqual(invoice, {"base_amount": 50.0, "tax_amount": 3.75, "total_amount": 53.75})

    def test_supplier_errors_are_distinct(self):
        odoo = Mock()
        odoo.search.return_value = []
        with self.assertRaisesRegex(SkillError, "No accessible commercial supplier"):
            find_partner(odoo, example(), 1)
        odoo.search.return_value = [{"vat": example()["vendor_vat"]}] * 2
        with self.assertRaisesRegex(SkillError, "Multiple commercial suppliers"):
            find_partner(odoo, example(), 1)
        odoo.search.return_value *= 51
        with self.assertRaisesRegex(SkillError, "Too many candidate suppliers"):
            find_partner(odoo, example(), 1)

    def test_odoo_authentication_error(self):
        config = {"url": "http://127.0.0.1:8069", "database": "test", "user": "test"}
        with patch.dict(os.environ, {"ODOO_API_KEY": "test-only"}), patch("odoo_connector.rpc.ServerProxy") as proxy:
            common = proxy.return_value
            common.version.return_value = {"server_version_info": [18]}
            common.authenticate.return_value = False
            with self.assertRaisesRegex(SkillError, "Odoo authentication failed"):
                Odoo(config, 1)
            common.authenticate.side_effect = xmlrpc.client.Fault(1, "server details")
            with self.assertRaisesRegex(SkillError, "^Odoo rejected authentication"):
                Odoo(config, 1)
            common.authenticate.side_effect = ConnectionResetError
            with self.assertRaisesRegex(SkillError, "connection failed during authentication"):
                Odoo(config, 1)

    def test_create_checks_confirmation_and_duplicate_before_write(self):
        odoo = Mock()
        payload = {"partner_id": 1, "ref": "TEST-REF"}
        preview = {"confirmation": "reviewed-preview"}
        invoice = example()
        with patch("odoo_connector.plan_invoice", return_value=(odoo, payload, preview)):
            with self.assertRaisesRegex(SkillError, "Confirmation differs"):
                create_draft(invoice, {}, "incorrect")
            odoo.call.assert_not_called()
            odoo.duplicate.return_value = True
            with self.assertRaisesRegex(SkillError, "duplicate"):
                create_draft(invoice, {}, preview["confirmation"])
            odoo.call.assert_not_called()
            odoo.duplicate.return_value = False
            odoo.url = "http://127.0.0.1:8069"
            odoo.call.side_effect = [1, [{
                "id": 1, "state": "draft", "amount_untaxed": invoice["base_amount"],
                "amount_tax": invoice["tax_amount"], "amount_total": invoice["total_amount"],
            }]]
            result = create_draft(invoice, {}, preview["confirmation"])
            self.assertEqual(result["status"], "created")
            self.assertEqual(result["odoo"]["state"], "draft")

    def test_cli_validation_without_odoo(self):
        result = subprocess.run(
            [sys.executable, ROOT / "scripts/vendor_bill.py", "validate",
             ROOT / "assets/invoice.example.json"], capture_output=True, check=True,
        )
        self.assertEqual(json.loads(result.stdout)["status"], "ready")


@unittest.skipUnless(FIXTURES.is_dir() and all(shutil.which(x) for x in
    ("pdftotext", "pdfinfo", "pdftoppm", "pdfunite", "tesseract")), "OCR fixture pack or tools unavailable")
class DocumentTests(unittest.TestCase):
    def test_native_pdf_without_ocr(self):
        with patch("document_extractor.run_tool", wraps=__import__("document_extractor").run_tool) as run:
            text = extract_text(FIXTURES / "documents/05_pdf_text_mixed_vat.pdf")
        self.assertIn("HM-2026-0987", text)
        self.assertNotIn("tesseract", [call.args[0] for call in run.call_args_list])

    def test_scan_and_image(self):
        for name, marker in (("13_pdf_scanned_image_only.pdf", "TB-2026-001"),
                             ("09_png_clean_scan.png", "FACTURA")):
            with self.subTest(name=name):
                self.assertIn(marker, extract_text(FIXTURES / "documents" / name).upper())

    def test_scanned_table_recovers_amounts_and_columns(self):
        text = extract_text(FIXTURES / "documents/13_pdf_scanned_image_only.pdf")
        for expression in (r"2\s+25,00\s+21%\s+50,00", r"1\s+18,00\s+21%\s+18,00"):
            self.assertRegex(text, expression)
        for total in ("68,00", "14,28", "82,28"):
            self.assertIn(total, text)

    def test_mixed_pdf_and_temporary_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            mixed = Path(directory) / "mixed.pdf"
            subprocess.run(["pdfunite", FIXTURES / "documents/05_pdf_text_mixed_vat.pdf",
                            FIXTURES / "documents/13_pdf_scanned_image_only.pdf", mixed], check=True)
            with patch("document_extractor.run_tool", wraps=__import__("document_extractor").run_tool) as run:
                text = extract_text(mixed)
            images = [call.args[1] for call in run.call_args_list if call.args[0] == "tesseract"]
            self.assertEqual(len(images), 1)
            self.assertFalse(images[0].parent.exists())
            self.assertIn("HM-2026-0987", text)
            self.assertIn("TB-2026-001", text.upper())

    @unittest.skipUnless(os.environ.get("RUN_LOCAL_OLLAMA") == "1", "enable local Ollama integration explicitly")
    def test_local_ollama(self):
        for fixture in ("05_pdf_text_mixed_vat", "13_pdf_scanned_image_only"):
            with self.subTest(fixture=fixture):
                text = extract_text(FIXTURES / "documents" / f"{fixture}.pdf")
                invoice = parse_invoice(text, "http://127.0.0.1:11434", "llama3.2")
                expected = json.loads((FIXTURES / "expected_json" / f"{fixture}.json").read_text())
                self.assertEqual(validate({**invoice, "currency": invoice["currency"] or "EUR"}), [])
                self.assertEqual(folded_text(invoice["vendor_name"]), folded_text(expected["vendor_name"]))
                for field in ("vendor_vat", "invoice_number", "invoice_date",
                              "base_amount", "tax_amount", "total_amount"):
                    self.assertEqual(invoice[field], expected[field], field)
                fields = ("quantity", "unit_price", "tax_rate")
                self.assertEqual([tuple(line[key] for key in fields) for line in invoice["lines"]],
                                 [tuple(line[key] for key in fields) for line in expected["lines"]])


@unittest.skipUnless(os.environ.get("SKILL_TEST_ODOO_CONFIG") and os.environ.get("SKILL_TEST_ODOO_INVOICE"),
                     "enable live read-only Odoo integration explicitly")
class OdooIntegration(unittest.TestCase):
    def test_preview_mixed_vat_and_reject_duplicate_and_unknown_supplier(self):
        config = tomllib.loads(Path(os.environ["SKILL_TEST_ODOO_CONFIG"]).read_text())
        invoice = json.loads(Path(os.environ["SKILL_TEST_ODOO_INVOICE"]).read_text())
        for line in invoice["lines"]:
            line["tax_rate"] = float(line["tax_rate"])
        odoo, payload, preview = plan_invoice(invoice, config)
        self.assertEqual(set(preview["taxes"]), {"10", "21"})
        self.assertFalse(odoo.duplicate(payload["partner_id"], payload["ref"]))
        before = odoo.call("account.move", "search_count", [[["company_id", "=", odoo.company_id]]])
        with self.assertRaisesRegex(SkillError, "No accessible commercial supplier"):
            plan_invoice({**invoice, "vendor_vat": "ZZ-RELIABILITY-UNKNOWN-1"}, config)
        existing = os.environ.get("SKILL_TEST_ODOO_DUPLICATE")
        if existing:
            duplicate = json.loads(Path(existing).read_text())
            with self.assertRaisesRegex(SkillError, "duplicate"):
                plan_invoice({**duplicate, "invoice_number": duplicate["invoice_number"].lower()}, config)
        self.assertEqual(odoo.call("account.move", "search_count", [[["company_id", "=", odoo.company_id]]]),
                         before)
