# ScholarLens — TP01 / Editorial edition

A responsive, account-based research-paper intelligence web application. Implements the TP01 requirements using PDF page extraction, an in-process BM25 retrieval index, optional Gemini RAG and structured research comparison. No external vector database or LangChain dependency is required. This is a single-instance hackathon MVP, not a hosted or independently security-audited service.

## Interface update

The editorial edition replaces the dark dashboard with a warm paper palette, serif headings, a horizontal research navigation, document collection and right-hand import tools. The backend, data schema and deployment settings are unchanged. Existing installations can use the three-file UI patch (`static/index.html`, `static/style.css`, `static/app.js`) without replacing the database or certificates. Stop the server, extract the patch into the existing project root, restart, and hard-refresh the browser.

## Run securely on macOS

Requirements: Python 3.12 or 3.13, Homebrew, Terminal. Extract the ZIP into a folder containing `app.py`.

```bash
cd ~/Downloads/ScholarLens_Editorial
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
brew install mkcert
bash start-https.sh
```

Open **https://localhost:8001**. Approve the system prompt to install the local mkcert CA. Keep Terminal open. This port is different from CareerBridge's 8000. Do not distribute the mkcert CA private key or the `.certs` directory. The local certificate works on the machine where its CA is trusted; it is not a public certificate. For quick loopback-only development without HTTPS, run `python app.py` and visit http://127.0.0.1:8001. Never expose that development server to the internet.

## Gemini AI (optional but needed for semantic synthesis)

Get your key from https://aistudio.google.com/apikey. Keep it in the backend environment, never in browser JavaScript, a public repository, or a chat message. The current code uses a configurable `GEMINI_MODEL` (default `gemini-3.5-flash-lite`, availability not live-verified). Set it to a model enabled for your key if necessary.

```bash
read -rs 'GEMINI_API_KEY?Gemini API key: '; echo
export GEMINI_API_KEY
export GEMINI_MODEL=gemini-3.5-flash-lite
bash start-https.sh
```

This `read` syntax is for macOS zsh; alternatively export the variable using your shell's secret-input mechanism. Restart the server after setting configuration. In the dashboard select Gemini AI synthesis and explicitly consent to sending selected excerpts. Without a key the extractive engine works locally: it returns quotes, explicit section evidence, comparison candidates and author-stated limitations. It does **not** pretend to infer semantic contradictions or answer questions in natural language. Gemini answers are filtered for quotes that actually occur on the cited page, but citation validity is not proof that an interpretation is correct. Research gaps are hypotheses requiring literature review.

## Demo

1. Create an account, then choose Add demo papers. These are labeled synthetic papers, not scientific publications.
2. Open Paper analysis; analyze either PDF to see objectives, methods, results, conclusions and limitations.
3. Compare papers to inspect differences in packet delivery and author-stated gaps. With Gemini enabled, try semantic comparison. The demo studies use different environments, so opposing numerical trends are not necessarily a contradiction.
4. Ask papers: `What packet delivery percentages were reported for adaptive routing?`
5. Open a citation to inspect the physical PDF page's extracted text and download the original PDF. Page numbering is 1-based physical page order, not necessarily printed page labels.
6. Revisit Notebook, export Markdown or print to PDF. Delete individual reports or papers, change password, or delete the account. Deleting a paper clears all saved reports for that account (conservative privacy choice).

## Public deployment (Render + GitHub)

Create a GitHub repository and upload the project files including the hidden `.github` workflows, but not local data, certificates, `.env`, or `.venv`. In Render create a Blueprint from the repository (`render.yaml` is included). Review the paid Starter plan and persistent disk before approving. Configure `GEMINI_API_KEY` as a secret (leave blank if you only want extractive mode), and adjust `GEMINI_MODEL` as needed. The service is designed for Render's HTTPS proxy and automatic public certificate provisioning; secure session cookies are enforced. Render supplies `RENDER_EXTERNAL_URL`; for another host set `PUBLIC_ORIGIN` to its exact HTTPS origin, `COOKIE_SECURE=1`, and terminate TLS at a trusted proxy. Use persistent `/app/data`; run only one application instance with SQLite. Use the real URL issued by your host on phone, tablet or desktop. Do not expose the raw HTTP container port publicly. No public URL has been provisioned by this package.

## Testing

```bash
pip install -r requirements-dev.txt
python -m pytest -q tests/test_app.py
python -m playwright install chromium
python tests/editorial_ui.py  # offline browser rendering/interaction checks
BASE_URL=https://localhost:8001 python tests/browser_smoke.py
python tests/live_smoke.py --base-url https://localhost:8001 --ca-bundle "$(mkcert -CAROOT)/rootCA.pem"
python tests/live_smoke.py --base-url https://localhost:8001 --ca-bundle "$(mkcert -CAROOT)/rootCA.pem" --ai
```

The browser must trust the local CA (do not disable certificate verification). The browser and API tests create synthetic accounts and attempt cleanup. CI runs the backend, Chromium and container build/smoke tests. Set the GitHub repository variable `PUBLIC_SITE_URL` after deployment, then run Live deployment verification; select real AI testing only after configuring Gemini. Docker local smoke test (isolated loopback, intentionally HTTP):

```bash
docker build -t scholarlens:1 .
docker run --rm -p 127.0.0.1:8001:8000 -e COOKIE_SECURE=0 -e ALLOW_INSECURE_NETWORK=1 -v scholarlens-data:/app/data scholarlens:1
```

## Architecture and limitations

- FastAPI, vanilla JavaScript, responsive CSS, SQLite WAL, pypdf, BM25 lexical RAG, optional Gemini JSON API. The suggested LangChain and ChromaDB are not compulsory and were replaced by a compact local retrieval engine for simpler deployment. BM25 may miss semantic synonyms and is not a vector/embedding search engine.
- 8 PDFs/account; 8 MB and 80 pages per PDF; 20 MB combined HTTP request; 240,000 extracted characters per document. PDFs are parsed on the server and stored in SQLite with extracted text. Scans require external OCR before upload; complex layouts, tables and math may extract imperfectly. Heading-based extraction may misclassify or omit unusual section formats; original sources are always available.
- PDF parsing and AI processing have bounded concurrency, input limits and rate limits, but untrusted document parsing is not isolated in a separate sandbox. Use a restricted demo audience until hardened for large-scale public use. No encrypted database-at-rest layer, email verification, password recovery, payment/billing, institutional SSO, or external literature discovery is included. Storage backups may retain deleted data according to hosting policy. SQLite is intended for one instance. The AI provider may have its own retention policy; only send authorized excerpts.
- Tests: see `TEST_RESULTS.txt`. Offline Chromium UI checks passed against mocked fetch responses captured from the real backend. Live browser networking, Gemini and Docker cloud deployment remain unverified in the development environment. The CI workflows are provided, not executed here.
