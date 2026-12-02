#!/usr/bin/env python3
import argparse
import json
import os
import sys
import tomllib
from pathlib import Path

from document_extractor import extract_text
from invoice import SkillError, strict_json, validate
from odoo_connector import create_draft, plan_invoice
from ollama_client import parse_invoice


def load_config(path):
    if path is None:
        return {}
    with path.open("rb") as stream:
        return tomllib.load(stream)


def load_invoice(path):
    with path.open("rb") as stream:
        content = stream.read(1_000_001)
    if len(content) > 1_000_000:
        raise SkillError("Invoice JSON exceeds the size limit.")
    return strict_json(content)


def report(invoice):
    issues = validate(invoice)
    return {"status": "needs_review" if issues else "ready",
            "issues": issues, "invoice": invoice}


def main():
    parser = argparse.ArgumentParser(description="Extract, review and create a draft vendor bill.")
    parser.add_argument("--config", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    extract = commands.add_parser("extract")
    extract.add_argument("document", type=Path)
    extract.add_argument("--output", required=True, type=Path)
    for name in ("validate", "preview", "create"):
        command = commands.add_parser(name)
        command.add_argument("invoice", type=Path)
        if name == "create":
            command.add_argument("--confirm", required=True)
    args = parser.parse_args()
    try:
        config = load_config(args.config)
        if args.command == "extract":
            ocr = config.get("ocr", {})
            ollama = config.get("ollama", {})
            text = extract_text(args.document, ocr.get("language", "spa+eng"))
            invoice = parse_invoice(text, ollama.get("url", "http://127.0.0.1:11434"),
                                    ollama.get("model", "llama3.2"))
            result = report(invoice)
            fd = os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(invoice, stream, indent=2, ensure_ascii=False, allow_nan=False)
                stream.write("\n")
        else:
            invoice = load_invoice(args.invoice)
            if args.command == "validate":
                result = report(invoice)
            elif args.command == "preview":
                _, _, preview = plan_invoice(invoice, config)
                result = {"status": "awaiting_confirmation", **preview}
            else:
                result = create_draft(invoice, config, args.confirm)
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
        return 2 if result["status"] in ("needs_review", "created_needs_review") else 0
    except SkillError as exc:
        print(json.dumps({"status": "error", "message": str(exc)}), file=sys.stderr)
    except FileExistsError:
        print('{"status":"error","message":"The output file already exists."}', file=sys.stderr)
    except OSError:
        print('{"status":"error","message":"Could not read or write a local file."}', file=sys.stderr)
    except (ValueError, KeyError, TypeError, AttributeError):
        print('{"status":"error","message":"Invalid configuration or input."}', file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
