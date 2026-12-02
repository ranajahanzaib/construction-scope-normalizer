# Contributing

Contributions that improve data quality, research validity, accessibility, documentation, or reliability are welcome.

## Set up the project

```bash
git clone https://github.com/ranajahanzaib/construction-scope-normalizer.git
cd construction-scope-normalizer
make setup
```

The local stack requires Python with `uv`, Node.js with `pnpm`, Go, and Rust/Cargo. See the [README](README.md) for the individual services and data workflows.

## Before opening a pull request

- Keep municipal source labels, weak labels, predictions, and human-reviewed labels distinct.
- Do not add permit records, personal information, secrets, API keys, credentials, or generated model artifacts.
- Check the source terms before adding or redistributing data.
- Add or update tests for behavior changes.
- Run the relevant checks; for a full local check, run:

  ```bash
  make test lint build
  ```

- Update user-facing documentation when commands, behavior, or research limitations change.

Open a pull request with a concise summary, the reason for the change, and the checks you ran. Link related issues when applicable. Report security vulnerabilities through the private process in [SECURITY.md](.github/SECURITY.md), not in a public issue.
