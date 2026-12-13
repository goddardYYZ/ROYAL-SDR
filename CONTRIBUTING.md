# Contributing

Please open an issue describing the problem or proposed feature before substantial changes. Keep the interface keyboard-driven, accessible and receive-only.

## Local checks

```bash
python3 -m py_compile royal_sdr.py
python3 -m unittest discover -s tests -v
python3 royal_sdr.py --demo
```

For receiver changes, describe the dongle model, Linux distribution, backend version and test results. Remove sensitive data from logs before sharing. Do not include captured private communications or personal configuration in commits.

Keep changes focused and update the README and changelog when appropriate. No contribution license is implied; the maintainer has not selected a project license yet.
