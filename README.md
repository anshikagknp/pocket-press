# Pocket Press

[Open Pocket Press](https://mypocketpress.vercel.app)

Turn a finished English PDF into an EPUB, cover, editable book listing and publishing checklist. Choose **Reflowable** for adjustable text and chapter editing or **Fixed layout** to preserve page designs and illustrations.

## Use the app

1. Upload a PDF up to 4 MB and 150 pages, or choose a sample.
2. Review your manuscript, byline and listing. Check the book preview.
3. Download and unzip the publishing kit. Upload the EPUB and cover separately in Amazon KDP, review the settings and submit from your account.

Fixed pages use images and preserve a text layer when available. Scans remain images. Check complex diagrams, tables and reading order in Kindle Previewer.

## Run locally

Use Python 3.12.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn main:app --reload
```

Open http://127.0.0.1:8000.

## Optional AI listings

The default workflow needs no API key. To enable AI drafts, set `GEMINI_API_KEY`, `GROQ_API_KEY` or `XAI_API_KEY` in the server environment, in that order of preference. Restart the server or redeploy after changes. Keep credentials out of source control.

Hosted conversions send the PDF to the server. Opting into AI sends the title and up to 6,000 characters of text to the named provider. Review its pricing and data terms first. Use local mode with AI off for confidential manuscripts.

## Tests

```sh
.venv/bin/python -m pip install httpx
.venv/bin/python -m unittest discover -s tests
```

## Deployment

Deploy the FastAPI entry point in `main.py` from the project root. Check hosting and dependency licences before commercial use. PyMuPDF offers AGPL and commercial licensing. Lato is distributed under the licence in `assets/OFL.txt`.
