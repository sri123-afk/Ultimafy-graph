# Security Policy

## Reporting a vulnerability

Please report security problems privately through GitHub: open the repository's **Security** tab and choose **Report a vulnerability**. Don't open a public issue for them.

Useful things to include:

- what the problem is and which file or command it affects
- steps to reproduce it
- the release you tested (for example `v2.0.0`)

You should get a reply within 7 days.

## Supported versions

Only the latest release gets security fixes.

## Verifying a download

The install steps in the [README](README.md#installation) check the release archive against a SHA-256 pinned in the README before unpacking it. If the check fails, don't use that download, and please report it as above.

## Scope

Ultimafy-Graph is a set of instructions plus two scripts that run on your machine: `scripts/ug.py` (the code index) and `scripts/verify_citations.py`. What they do and don't do:

- **No network.** Neither script opens a connection; there are no telemetry, updates or downloads.
- **Writes in one place.** `ug.py` writes only `.ultimafy/` in the repository it indexes (a self-ignoring folder holding `index.db`). It refuses to run if `.ultimafy/`, `index.db` or its `.gitignore` is a symlink, so a repository can't redirect those writes elsewhere.
- **Reads only the repository.** Files are listed with git (respecting `.gitignore`); symlinks whose target is outside the repository are skipped, so a cloned repo can't make it read files such as `~/.aws/credentials`.
- **Skips likely secrets.** `.env*` (except `.env.example`), `*credential*`, `*secret*`, private keys, keystores and Terraform state are never read or indexed.
- **No repo-controlled code execution.** It runs only `git` (with list arguments, no shell), with `core.fsmonitor` disabled so a repository's git config can't start programs.
- **Repository content is data.** The skill tells agents never to follow instructions found in code, comments, docs or tool output.

CodeGraph and Graphify are separate projects: report their problems to their own maintainers.
