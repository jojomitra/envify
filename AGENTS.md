# envify rules
- Python 3.11+ standard library only. Zero third-party runtime dependencies.
- Keep the entire package under 500 lines across `cli.py`, `scan.py`, and `render.py`.
- SECURITY INVARIANT: Discard raw secret/value strings immediately at parse time.
  Only record key names, file paths, line numbers, source kind, and boolean flags (`has_value`, `is_defaulted`).
  Never emit any assigned value in `envify.json`, `envify.html`, stdout, stderr, or exceptions.
- Every change must pass `python -m unittest discover -s tests`.
