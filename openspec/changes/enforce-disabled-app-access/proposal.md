# Proposal

Quota disablement must stop new use of a resource without destroying it. Enforce the status already owned by each App or Roster Agent, preserving authorized export and deletion.

## Capabilities

- New: `app-availability`.
- Modified: `agent-v2-access` and `agent-v2-workflow-execution`.

Out of scope: calculating limits, choosing or disabling excess resources, changing publication or entry-point switches, and changing list membership, sorting or projections in Studio, Recents or Explore. No schema migration is required. Public WebApps distinguish quota disablement with `403 webapp_disabled`.
