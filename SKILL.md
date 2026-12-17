---
name: envify
description: Trace environment variables across code, .env files, docker-compose, and GitHub Actions without reading secret values.
---

Run `uvx envify . --check` before changing config, Docker, or CI files.
Inspect `envify.json` (key names and `file:line` locations only, never secret values)
to find missing `.env.example` entries, dead variables, or unreferenced GitHub Actions secrets.
