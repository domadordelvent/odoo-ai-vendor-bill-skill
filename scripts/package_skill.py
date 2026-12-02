#!/usr/bin/env python3
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    "SKILL.md", "README.md", "LICENSE", "requirements.txt",
    "scripts/document_extractor.py", "scripts/invoice.py", "scripts/odoo_connector.py",
    "scripts/ollama_client.py", "scripts/vendor_bill.py",
    "scripts/package_skill.py",
    "references/installation.md", "references/odoo.md", "references/testing.md",
    "assets/config.example.toml", "assets/invoice.schema.json", "assets/invoice.example.json",
    "assets/invoice.example.txt",
)


def main():
    parser = argparse.ArgumentParser(description="Build the allowlisted Agensi skill ZIP.")
    parser.add_argument("--output", type=Path, default=ROOT / "dist/odoo-ai-vendor-bill-skill.zip")
    output = parser.parse_args().output.resolve()
    if output.suffix != ".zip":
        parser.error("--output must end in .zip")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as directory:
        draft = Path(directory) / "skill.zip"
        with ZipFile(draft, "w", ZIP_DEFLATED) as archive:
            for name in FILES:
                source = ROOT / name
                if source.resolve() != source or not source.is_file():
                    raise SystemExit(f"Missing or redirected package entry: {name}")
                archive.write(source, name)
        size = draft.stat().st_size
        if size >= 50_000_000:
            raise SystemExit("Skill ZIP must be smaller than 50 MB.")
        draft.replace(output)
    print(f"{output} ({size:,} bytes)")


if __name__ == "__main__":
    main()
