# Security policy — SSH Vault

## Supported versions

Only the latest release (currently **2.3.0**) receives security fixes.

## Reporting a vulnerability

Report privately to the maintainer (not in a public issue). Include the version (`sv --version`), steps to
reproduce, and the impact. **Never include real passwords, private keys or vault files.** Use synthetic test
credentials and a disposable test server.

You should get an acknowledgement within 5 working days. Fixes follow
[docs/security/INCIDENT_RESPONSE.md](docs/security/INCIDENT_RESPONSE.md).

## Documents

| Document | Contents |
|---|---|
| [docs/SECURITY.md](docs/SECURITY.md) | How the vault, host keys, terminal access and backups protect your data |
| [docs/security/THREAT_MODEL.md](docs/security/THREAT_MODEL.md) | Assets, trust boundaries, STRIDE threats and mitigations |
| [docs/security/AUDIT_REPORT.md](docs/security/AUDIT_REPORT.md) | 2.3.0 audit: findings, fixes, verification, release decision |
| [docs/security/HARDENING.md](docs/security/HARDENING.md) | Settings a user can tighten, and what each one costs |
| [docs/security/INCIDENT_RESPONSE.md](docs/security/INCIDENT_RESPONSE.md) | What to do if a vault, key or server may be compromised |
| [docs/security/RELEASE_CHECKLIST.md](docs/security/RELEASE_CHECKLIST.md) | Security checks before every release |

SSH Vault has had an internal review only. It has **not** had an independent professional penetration test, and
it makes no claim to be completely secure.
