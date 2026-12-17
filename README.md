# envify

Trace every environment variable across code, `.env` files, Docker Compose, and GitHub Actions, and see what is missing, unused, or unprovisioned.

![envify matrix](docs/matrix.png)

## Quickstart

```sh
uvx --from git+https://github.com/jojomitra/envify envify .            # write envify.json and envify.html
uvx --from git+https://github.com/jojomitra/envify envify . --check    # exit 1 on an unguarded code read with no .env.example, compose, or CI provisioning
```

Open `envify.html` for the full key-by-key lineage matrix, or read `envify.json` in scripts.

## Why values never leak

envify records only key names, file paths, line numbers, source kinds, and two booleans (`has_value`, `is_defaulted`). Raw values are dropped at parse time, before any report is built. Nothing assigned to a variable is ever written to `envify.json`, `envify.html`, stdout, stderr, or exceptions, so reports are safe to commit, share, and paste into a ticket.

## Detected sources

| Source | What is read |
| --- | --- |
| JavaScript / TypeScript | `process.env.X`, `process.env["X"]`, `import.meta.env.X` |
| Python (AST) | `os.environ["X"]`, `os.environ.get("X")`, `os.getenv("X")` |
| Dotenv | Keys in `.env`, `.env.example`, `.env.*` |
| Docker Compose | `environment:` entries and `${VAR}` / `${VAR:-default}` interpolation |
| GitHub Actions | `${{ secrets.X }}`, `${{ vars.X }}`, and workflow `env:` keys |

## Drift flags

| Flag | Meaning |
| --- | --- |
| `missing_in_example` | Used in code, compose, or dotenv but absent from `.env.example` |
| `unused_in_code` | Declared in dotenv or compose but never read by code |
| `gha_secret_unreferenced` | `${{ secrets.X }}` never used outside the secrets reference itself |

`--check` fails only when a non-defaulted code read has no `.env.example`, compose, or CI provisioning.

## Agent skill

Copy [`SKILL.md`](SKILL.md) into your agent's skills directory to have envify run before config, Docker, or CI changes.

