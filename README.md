# Steelmate storefront and CMS

This repository contains two separate builds:

- **Functional application:** `app/` — server-backed storefront and CMS with persistent SQLite data. Run instructions, scope and limitations: [FUNCTIONAL_BUILD.md](FUNCTIONAL_BUILD.md).
- **Approved design review:** `dist/index.html` — unchanged static prototype with 20 numbered screens. The existing Sites hosting manifest still serves this static review, not the server-backed application.

The functional application source passed the API, JavaScript view and headless browser checks in [GitHub Actions run 47264855316](https://github.com/masautocare/steelmate/actions/runs/47264855316). Payment integration is excluded. The functional application is not deployed to a public server.

## Original approved review documentation

Approved interactive design review with 20 numbered screens. Static HTML, CSS and JavaScript are in `dist/index.html`; no dependency installation or compilation is required. Serve `dist/` using a static web server.

The static review contains the prototype, not a finished commerce backend. Payment is intentionally absent. Authentication, durable catalogue/content writes and real uploads are not implemented. See `VERIFICATION.md` for checked behavior and outstanding functionality.

CMS is desktop only. Dashboard 13 and Orders 18 are grouped under E-commerce features. CMS screens remain 14, 15, 16, 17, 19 and 20. Product categories on screen 15 have category name and parent category; category description and image insertion were removed as approved.

The hosted review uses the existing Sites identity in `.openai/hosting.json`. This manifest contains no secrets.
