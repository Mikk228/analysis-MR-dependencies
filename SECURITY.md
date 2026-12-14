# Security policy

## Report a vulnerability

Please keep vulnerability details out of public issues, pull requests, and CI logs.
Open the [Security tab](https://github.com/Mikk228/analysis-MR-dependencies/security)
and select **Report a vulnerability** if the button is available.

If private reporting is unavailable, [request a private contact](https://github.com/Mikk228/analysis-MR-dependencies/issues/new)
from @Mikk228. Use only “Private contact requested” in the public issue.
Wait for a private channel before sharing technical details.

In the private report, include the affected commit or image tag, GitLab and Runner versions,
the expected behavior, and the impact. Use a minimal example with synthetic data.
Never include a live token, private repository content, or a copy of the SQLite cache.
If a token was exposed, revoke it and replace it before sharing the report.

## Scope

Report issues affecting the analyzer, Docker image, or GitLab CI template. Indicate whether
the issue affects the current `main` branch if you can check safely. For older deployments,
include the exact revision. The project does not publish a release support schedule.

## Operating MR Guard

- Give the analysis job a dedicated read-only token with access to the projects it needs.
- Leave automatic retries off unless needed. Keep `MR_GUARD_RETRY_TOKEN` separate and limit the write token to trusted protected pipelines.
- Treat CI configuration, caches, and artifacts as sensitive. Reports may contain internal paths and symbol names.
- Keep secrets out of untrusted fork pipelines. If contributors can change the job or write to its cache, run the mandatory check in a separately controlled environment.

See the [deployment guide](README.md) for the token settings and merge checks.
