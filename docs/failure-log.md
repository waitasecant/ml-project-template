# Failure log

One entry per real failure. This becomes the README's "Failure analysis" section, so record failures as they happen.

## YYYY-MM-DD — <short title>
- **Symptom:** what you saw (metric drop, crash, wrong output).
- **Detected by:** which eval, test, alert or manual check caught it, and how long it went unnoticed.
- **Root cause:**
- **Fix:**
- **Regression guard:** the test or eval case added so it can't silently return.
