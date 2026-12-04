# Steelmate storefront and CMS review

Approved interactive design review with 20 numbered screens. Static HTML, CSS and JavaScript are in `dist/index.html`; no dependency installation or compilation is required. Serve `dist/` using a static web server.

This repository contains the review prototype, not a finished commerce backend. Payment is intentionally absent. Authentication, durable catalogue/content writes and real uploads are not implemented. See `VERIFICATION.md` for checked behavior and outstanding functionality.

CMS is desktop only. Dashboard 13 and Orders 18 are grouped under E-commerce features. CMS screens remain 14, 15, 16, 17, 19 and 20. Product categories on screen 15 have category name and parent category; category description and image insertion were removed as approved.

The hosted review uses the existing Sites identity in `.openai/hosting.json`. This manifest contains no secrets.
