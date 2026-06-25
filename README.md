# Image URL Compare — demo

Compare two image URLs (legacy CDN vs new processor) with pixel diff and an HTML side-by-side report.

Sanitized open-source demo extracted from internal QA tooling for a **thumbnail microservice migration** (pairwise test matrix + Jenkins job — not included here).

## Features

- URL input from CLI, file, or parsed curl commands
- WebP / Accept header negotiation
- PIL-based similarity + visual diff images
- HTML report (Jinja2)
- pytest suite + optional GitHub Actions CI

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m pytest tests/ -v
python -m src.main -u "https://picsum.photos/seed/1/200/300" "https://picsum.photos/seed/1/200/300?grayscale" -o reports/demo
open reports/demo/report.html
```

## Architecture

```
URLs / curl → URLHandler → APIClient (download) → ImageProcessor (diff) → ReportGenerator (HTML)
```

## Configuration

Defaults in `config/settings.py` use fictional `*.demo-cdn.local` hosts. Override via CLI:

```bash
python -m src.main -f examples/urls.txt --original-host origin.demo-cdn.local --comparison-host processor.demo-cdn.local
```

## License

MIT — demo code; no warranty.
