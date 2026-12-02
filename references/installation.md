# Local installation

Install Python 3.11 or later, Tesseract and its `spa` and `eng` language data, and the Poppler command-line tools. On Debian or Ubuntu, install `python3-venv poppler-utils tesseract-ocr tesseract-ocr-spa tesseract-ocr-eng` using the system package manager. On macOS, Homebrew provides `poppler`, `tesseract` and `tesseract-lang`.

Create a Python virtual environment and install `requirements.txt`:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

Install Ollama from its [official site](https://ollama.com/download) and ensure the service listens on loopback. Run `ollama pull llama3.2` once. The initial download requires network access. Select a different local model using the example configuration if it supports JSON-schema structured output. For a strict offline deployment, disable Ollama cloud features using `OLLAMA_NO_CLOUD=1` on the Ollama server and keep the service on loopback.

Run from the skill folder. `extract` accepts a caller-selected existing input and a new output file. The script creates the output with owner-only permissions where supported. The CLI writes structured results to stdout for the local caller. Those results may contain invoice data. Direct stdout to private storage if capturing it, and keep it out of shared logs. Diagnostics on stderr omit raw document data, prompts, model replies and secrets.

PDF text is extracted page by page. Pages with fewer than 20 alphanumeric characters in their text layer are rendered and sent to OCR. Scanned pages and standalone images use local background normalization and whitespace-preserving OCR. Images are limited to 25 megapixels and scaled to at most 2,500 pixels on the longest edge for OCR. A page with a sparse scan and a sufficiently long digital header may still need manual review. Rendered pages are held in a private temporary directory and removed on normal completion and handled errors. Limits are 25 MB per input, 30 PDF pages, 30,000 extracted characters and a 45-second timeout per OCR/PDF tool call. Use a constrained local executor for untrusted files.

## Dependencies and licence

Project code uses the MIT licence. Python is PSF-licensed. The Python validator `jsonschema` is MIT-licensed. Pillow is separately installed under its HPND licence. Tesseract is Apache-2.0. Poppler binaries are invoked as separate command-line programs, and their GPL-covered code is neither linked into the skill nor shipped in the ZIP. Ollama is MIT-licensed. Llama 3.2 is separately downloaded under Meta's model terms. Odoo runs independently and communicates over XML-RPC. The ZIP contains no dependencies, models or Odoo files.

- [jsonschema licence](https://github.com/python-jsonschema/jsonschema)
- [Tesseract licence](https://github.com/tesseract-ocr/tesseract/blob/main/LICENSE)
- [Poppler](https://poppler.freedesktop.org/)
- [Ollama licence](https://github.com/ollama/ollama/blob/main/LICENSE)
- [Llama 3.2 model terms](https://www.llama.com/llama3_2/license/)
