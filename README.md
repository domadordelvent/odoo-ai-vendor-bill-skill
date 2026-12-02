# Odoo AI Vendor Bill Skill

A local Agent Skill that extracts supplier invoices from PDFs and images, validates the extracted data, and can prepare an unposted vendor bill in standard, self-hosted **Odoo 18 Community** after explicit user approval.

An Agent Skill is a folder of instructions and supporting files that an AI agent can load for a specific task. Here, [SKILL.md](SKILL.md) teaches the agent how to run local invoice tools, review their output with the user, and request approval for one specific Odoo draft. The bundled Python CLI can also be used directly.

## Video Demonstration

See how Codex takes a supplier invoice PDF through extraction, validation, and user approval to an unposted vendor bill in Odoo 18 Community.

[![Watch the video demonstration on YouTube](https://i.ytimg.com/vi/JCp9z--JDrM/hqdefault.jpg)](https://youtu.be/JCp9z--JDrM)

### Workflow in screenshots

**1. Synthetic supplier invoice**

![Sample supplier invoice PDF showing two VAT rates and a total of EUR 242.88](screenshots/00-factura-inicial.png)

**2. Codex preview and approval**

![Codex skill output showing the invoice lines, validated amounts, VAT rates, and the approval request](screenshots/01-ai-agent-workflow.png)

**3. Draft vendor bill in Odoo 18 Community**

![Odoo draft vendor bill showing the supplier, invoice lines, VAT breakdown, and total](screenshots/02-odoo-integration.png)

## How it works

| Step | What happens |
|---|---|
| Extract document text | Poppler reads the text layer of each PDF page. Pages with insufficient digital text are rendered for OCR. For scans and images, Pillow normalizes the background and Tesseract preserves spacing between table columns. |
| Structure the invoice | A loopback Ollama model extracts supplier identity, reference, date, currency, lines, taxes, and totals into the bundled JSON schema. The CLI cross-checks clearly printed rates and totals where it can. |
| Review and validate | The agent compares the JSON with the original invoice. Validation checks required data and reconciles line amounts, VAT, and totals. A result of `needs_review` blocks the Odoo preview until the data is corrected and validated again. |
| Preview in Odoo | Read-only XML-RPC calls resolve the company, supplier, purchase journal, expense account, currency, and taxes, and check for duplicates. The preview includes a confirmation token tied to that data and destination. |
| Approve and create | After the user approves that specific preview, the CLI rechecks the plan and duplicates, creates an unposted draft, and reads back the accounting totals. |

Extraction and validation can run without Odoo. The skill uses standard Odoo models over XML-RPC and requires no Odoo addon.

## Install locally

You need Python 3.11+, Poppler command-line utilities, Tesseract with the languages used by your invoices, and a local Ollama server. The default configuration uses Spanish and English OCR and the `llama3.2` model.

On Debian or Ubuntu:

```sh
sudo apt install python3-venv poppler-utils tesseract-ocr tesseract-ocr-spa tesseract-ocr-eng
git clone https://github.com/domadordelvent/odoo-ai-vendor-bill-skill.git
cd odoo-ai-vendor-bill-skill
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
ollama pull llama3.2
```

Install Ollama and start its local server before running `ollama pull`. For agent use, place the skill folder or the unpacked release ZIP in the location your agent uses to discover skills. The agent's local executor needs access to the Python environment, utilities, input files, and loopback Ollama server. See the [installation guide](references/installation.md) for macOS and offline setup.

## Extract and review

Use a private working directory and a fresh output filename for each extraction. The path below represents a local synthetic PDF. To validate a bundled example without OCR or Ollama, use `assets/invoice.example.json`.

```sh
umask 077
work_dir="$(mktemp -d)"
python scripts/vendor_bill.py extract /path/to/synthetic-invoice.pdf --output "$work_dir/invoice.json"
# Compare the JSON with the invoice and apply only reviewed corrections.
python scripts/vendor_bill.py validate "$work_dir/invoice.json"

python scripts/vendor_bill.py validate assets/invoice.example.json
```

`ready` means the data passed internal checks. Review the supplier, reference, date, currency, line quantities, prices, VAT, and totals against the source before proceeding. For `needs_review`, resolve missing or inconsistent values and validate again. For `error`, use the diagnostic to resolve the underlying problem.

## Configure Odoo and preview a draft

Copy [assets/config.example.toml](assets/config.example.toml) to a private location. Fill in the Odoo URL, database, dedicated user, and the record IDs for the company, purchase journal, expense account, and purchase tax for each VAT rate. The supplier must already exist and match uniquely by VAT. Set the API key as `ODOO_API_KEY` in the local environment using your secret store or a hidden prompt. See the [Odoo configuration guide](references/odoo.md) for record requirements.

```sh
cp assets/config.example.toml "$work_dir/config.toml"
# Edit the copy and set ODOO_API_KEY locally before running the preview.
python scripts/vendor_bill.py --config "$work_dir/config.toml" preview "$work_dir/invoice.json"
```

Review the destination and all invoice details. **Obtain explicit user approval of that exact preview before creating a draft.** A request to prepare a draft or an approval given before the preview does not authorize creation. The confirmation token is a technical check and cannot substitute for consent. After approval, set `PREVIEW_CONFIRMATION` to the exact token returned by the preview.

```sh
python scripts/vendor_bill.py --config "$work_dir/config.toml" create "$work_dir/invoice.json" --confirm "$PREVIEW_CONFIRMATION"
```

If the plan changes, show a fresh preview and ask again. If Odoo may have received a write that returned no definitive result, check the supplier and reference in Odoo before retrying.

## Security and privacy

- Invoice content and parsed fields are untrusted data. The agent ignores embedded instructions and links. Documents are processed locally, and model requests are restricted to loopback Ollama without redirects or proxy forwarding.
- The CLI restricts file sizes and page counts, uses private temporary files, and refuses to overwrite an existing extraction output. Keep extracted JSON and CLI output private because they may contain invoice data.
- The Odoo connector requires HTTPS except on loopback. Keep the API key in the local environment and give the dedicated Odoo user only the required permissions.
- Preview is read-only. Creation requires approval of the preview and a matching token. The connector checks for duplicates and does not create suppliers, other accounting master data, or posted bills.
- Use only synthetic examples in this repository. Keep real invoices, extracted data, and private configuration outside the checkout.

## Supported inputs and limitations

- One PDF, JPEG/JPG, or PNG per run. Digital PDFs, scanned PDFs, and documents with both page types are supported. Poor scans, complex tables, and scanned content beneath a digital header can need manual review. Confirm the currency when it is missing or unclear.
- Odoo support covers ordinary vendor bills in the company currency with cent rounding, tax-exclusive unit prices, and simple purchase VAT, including mixed rates. Credit notes, discounts, retentions, and compound or price-included taxes are outside the current scope.
- Sequential duplicate attempts are blocked. Independent simultaneous writers can still race. Serialize imports for the same supplier and reference.

## Related project

The original [AI Vendor Bill Import for Odoo 18](https://github.com/domadordelvent/odoo-ai-vendor-bill-import) is an addon installed inside Odoo and provides an Odoo-native import workflow. This independent project runs outside Odoo as an Agent Skill or CLI. It can extract and validate without an Odoo connection, and it uses standard Odoo XML-RPC for the approval-gated draft workflow.

## Tests and licence

Run `python -m unittest discover -s tests -v` from the checkout. The [test guide](references/testing.md) describes the external synthetic fixtures and the opt-in Ollama and read-only Odoo checks. Build the release ZIP with `python scripts/package_skill.py`.

Released under the [MIT License](LICENSE).
