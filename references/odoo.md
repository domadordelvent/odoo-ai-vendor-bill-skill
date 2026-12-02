# Standard Odoo 18 Community connection

Copy `assets/config.example.toml` to a private configuration file and fill in the Odoo URL, database and login. Use HTTPS for a remote instance. Plain HTTP is accepted only on loopback. Generate a key for a dedicated Odoo user and set it as `ODOO_API_KEY` in the local runtime using your usual secret store or a hidden interactive prompt. Set permissions to read the company and relevant supplier, currency, accounting and tax records, and to create and read vendor bills only within the intended company. Odoo enforces the user's permissions. Use a test database to check those permissions first.

Configure the numeric record IDs for the company, purchase journal, expense account and matching purchase taxes. The connector checks account and journal currency and company, and verifies the configured tax is active, purchase, percentage-based, tax-exclusive and has the extracted rate. Use explicit mapping `"0" = 0` for no applied tax, or specify an existing 0% tax ID when the local reporting setup requires one. Use the exact commercial supplier VAT, including a country prefix when it is stored in Odoo. The connector normalizes case and punctuation and rejects ambiguous matches.

```sh
python3 scripts/vendor_bill.py --config /private/config.toml preview /private/invoice.json
python3 scripts/vendor_bill.py --config /private/config.toml create /private/invoice.json --confirm TOKEN
```

The preview makes read calls only. Its confirmation token ties the write to the JSON, destination and resolved payload. It is not a credential and does not replace explicit user approval. The connector checks existing noncancelled vendor bills and refunds for the same company, commercial supplier and case-insensitive exact reference. Independent simultaneous writers can still race. Serialize imports for the same supplier and reference. An unknown write outcome requires checking Odoo before issuing a second write.

The connector compares Odoo's saved untaxed amount, tax and total with the source amounts and reports differences as `created_needs_review`. That status retains the saved draft so a user can resolve fiscal positions, rounding or account configuration in Odoo. The source document remains local. The connector creates no contacts, products, taxes or accounts and exposes no posting command.
