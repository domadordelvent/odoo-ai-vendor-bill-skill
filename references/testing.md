# Verification

From a source checkout, run `python3 -m unittest discover -s tests -v`. The basic suite checks schema validation, mixed VAT, supplier diagnostics, failed connections, and the draft confirmation and duplicate guards using a test double.

Document tests use the original project's synthetic test pack from a sibling checkout. Set `ORIGINAL_INVOICE_FIXTURES` to use another copy. They exercise native, scanned and mixed PDFs and PNG images with local Poppler and Tesseract. Set `RUN_LOCAL_OLLAMA=1` to compare recovered invoice fields, line quantities, prices and rates against the image-only and mixed-VAT fixtures using a local `llama3.2` model.

## Live Odoo 18 integration

Use only a test database. Set `ODOO_API_KEY` locally and provide these paths in your environment to enable the read-only integration test:

- `SKILL_TEST_ODOO_CONFIG` points to a configured test company, purchase journal, expense account and 10% and 21% purchase taxes.
- `SKILL_TEST_ODOO_INVOICE` points to validated synthetic mixed-VAT JSON for an existing test supplier with an unused reference.
- `SKILL_TEST_ODOO_DUPLICATE` optionally points to reviewed JSON for a bill already in that company.

The live automated test verifies preview, supplier rejection and duplicate detection. To verify saved totals, present the exact synthetic preview to the user and obtain explicit approval before running `create` with that preview's token. See [Odoo configuration](odoo.md).

The synthetic test pack and tests are kept out of the distribution ZIP.
