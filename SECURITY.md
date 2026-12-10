# Security Policy

## Reporting a vulnerability

Please report security problems privately through GitHub: open the repository's **Security** tab and choose **Report a vulnerability**. Don't open a public issue for them.

Useful things to include:

- what the problem is and which file or command it affects
- steps to reproduce it
- the release you tested (for example `v1.0.1`)

You should get a reply within 7 days.

## Supported versions

Only the latest release gets security fixes.

## Verifying a download

The install steps in the [README](README.md#installation) check the release archive against a SHA-256 pinned in the README before unpacking it. If the check fails, don't use that download, and please report it as above.

## Scope

Ultimafy-Graph is a set of instructions and helper scripts that run on your machine. CodeGraph and Graphify are separate projects: report their problems to their own maintainers.
