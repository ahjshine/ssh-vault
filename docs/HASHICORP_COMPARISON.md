# SSH Manager, SSH Vault and HashiCorp

SSH Vault is the Windows successor to SSH Manager 0.1. It keeps a single user's inventory and encrypted
credentials on their PC. HashiCorp Vault manages secrets centrally. HashiCorp Boundary brokers access to
targets. The strongest overlap with this desktop client is in Boundary's session controls.

## What HashiCorp does better

| Capability | How HashiCorp handles it | What SSH Vault 2.4.0 provides |
|---|---|---|
| Temporary SSH credentials | [Vault SSH](https://developer.hashicorp.com/vault/docs/secrets/ssh) issues signed SSH certificates or one-time passwords for configured hosts. | Locally saved keys and passwords. No SSH certificate authority or OTP service. |
| Expiration and revocation | [Vault leases](https://developer.hashicorp.com/vault/docs/concepts/lease) manage tokens and supported dynamic secrets centrally. | Maximum unlock time and one-use launch approvals. A lock invalidates pending approvals. The underlying SSH credential remains valid. |
| Session termination | Boundary's controller sets session expiry and connection limits. Workers can cancel connections centrally. | Integrated connections have optional time limits and can end on lock, including shared tabs, SFTP and tunnels. External OpenSSH processes are independent. |
| Authorization | [Vault policies](https://developer.hashicorp.com/vault/docs/concepts/policies) and Boundary grants let administrators restrict identities and resources across a team. | User-configured restrictions can block external launches for a server or any jump host. Windows users with access to the local vault can change their settings. |
| Credential isolation | [Boundary SSH targets](https://developer.hashicorp.com/boundary/docs/targets/create/ssh) can use worker-side credential injection on supported deployments. | Integrated-only mode avoids handing credentials to the external terminal launcher. The desktop app still decrypts credentials locally. |
| Audit and review | [Vault audit devices](https://developer.hashicorp.com/vault/docs/audit) can send records to separate destinations with sensitive fields hashed. [Boundary recording](https://developer.hashicorp.com/boundary/docs/session-recording) can capture supported sessions. | Chained local activity records and a verified redacted JSONL export. Timing remains visible. No remote audit sink or terminal recording. |
| Recovery and history | [Vault KV v2](https://developer.hashicorp.com/vault/docs/secrets/kv/kv-v2) keeps versions of individual secrets and supports recovery of soft-deleted versions. | Encrypted backups and local key rotation. Changing the master password does not change a remote server password. |

**Why the distinction matters.** A certificate expiring can prevent a new login while an existing SSH session
keeps running. Ending an integrated connection does not revoke its key. To control both, deploy credential
issuance and session enforcement where the target machines or their access gateway can enforce them.

## Code reviewed

The links pin the exact public source revisions reviewed for this comparison. SSH Vault uses an independent
Python and Qt implementation. No HashiCorp source was incorporated. See the upstream
[Vault license](https://github.com/hashicorp/vault/blob/1dbd3f21bceca24be1b451bdc071e2d8711686a3/LICENSE) and
[Boundary license](https://github.com/hashicorp/boundary/blob/eeb38a1a84eb17f5770ce51f77663413c9e4ecc3/LICENSE).

| Area | Upstream code | Desktop implementation |
|---|---|---|
| Credential issuance and lifecycle | [SSH certificate signing](https://github.com/hashicorp/vault/blob/1dbd3f21bceca24be1b451bdc071e2d8711686a3/builtin/logical/ssh/path_issue_sign.go#L57), [OTP creation](https://github.com/hashicorp/vault/blob/1dbd3f21bceca24be1b451bdc071e2d8711686a3/builtin/logical/ssh/path_creds_create.go#L174), [lease expiry](https://github.com/hashicorp/vault/blob/1dbd3f21bceca24be1b451bdc071e2d8711686a3/vault/expiration.go#L318) | [Unlock timer and local launch approvals](../sshvault/app.py) |
| Session lifetime | [Target expiration and connection limits](https://github.com/hashicorp/boundary/blob/eeb38a1a84eb17f5770ce51f77663413c9e4ecc3/internal/daemon/controller/handlers/targets/target_service.go#L969-L980), [worker cancellation](https://github.com/hashicorp/boundary/blob/eeb38a1a84eb17f5770ce51f77663413c9e4ecc3/internal/daemon/worker/session/session.go#L364-L393) | [Shared session management](../sshvault/ui/sessions.py), [pending authentication](../sshvault/ssh/client.py) |
| Permissions and credentials | [Vault ACL parsing](https://github.com/hashicorp/vault/blob/1dbd3f21bceca24be1b451bdc071e2d8711686a3/vault/policy.go#L308), [Boundary grants](https://github.com/hashicorp/boundary/blob/eeb38a1a84eb17f5770ce51f77663413c9e4ecc3/internal/perms/grants.go), [worker credentials](https://github.com/hashicorp/boundary/blob/eeb38a1a84eb17f5770ce51f77663413c9e4ecc3/internal/daemon/controller/handlers/targets/credentials.go#L26) | [Server and jump-host checks](../sshvault/core/context.py), [standalone commands](../sshvault/cli.py) |
| Audit privacy | [Vault audit hashing](https://github.com/hashicorp/vault/blob/1dbd3f21bceca24be1b451bdc071e2d8711686a3/audit/entry_formatter.go#L692) | [HMAC chain and redacted export](../sshvault/core/activity.py) |

See the [configuration guide](USER_GUIDE.md#8b-access-controls), [security model](SECURITY.md)
and [regression tests](../tests/test_access_controls.py).
