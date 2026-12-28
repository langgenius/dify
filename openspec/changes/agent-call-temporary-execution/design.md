## Context

The existing Call repository owns admission, a single active context claim and terminal delivery. A mutable Parent draft ID alone cannot reproduce the effective runtime settings across workers or turns.

## Decisions

The trusted runtime builder captures only the capabilities used for the admitted Parent. The launch gateway seals that configuration under the tenant and original Parent run. The original Parent run ID pins a temporary context. Continued calls recheck current authorization and reuse the sealed capture. Tool references and the capabilities associated with them are reauthorized when building the child request.

Temporary runs use the real local execution worker and their own context-owned workspace. The workspace starts with an empty Home. The shell creates a scoped output directory. A terminal checkpoint records the child session against its active generation and terminal fingerprint before completing the Call.

The temporary runtime exposes the active-Call mailbox and hides general Agent config operations. Its skill download path signs only a named captured archive for the exact live run. The child can request supplemental input. It has no Parent delegation capability or independent asset log.
