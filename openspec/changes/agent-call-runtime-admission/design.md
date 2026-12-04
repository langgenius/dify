# Design

The internal Parent registration is built from the server-resolved runtime context and actual native run identity. It stores the exact configuration identity and only the delegation facts the Call service needs. A registration replay must match those facts and the root deadline. Older Parent registrations lack these facts and cannot authorize new delegation.

Admission takes the trusted Parent scope and a request containing only business input. The Call service loads the registered configuration, checks the real actor and invokes the existing target resolver for its authorized exact identity. An app-scoped EndUser keeps the original App identity throughout native descendants. API account executions check active workspace membership and effective resource run grants.

Dispatch applies the same policy before claiming the queued Call. The existing transaction checks ownership, deadline, expected Call state and context generation again when persisting the claim. A fresh External Call preflights the current asset at admission and pins the live connection on claim. A previously pinned version cannot be silently replaced.

The material gate can check explicit upload references authorized by the Parent input path. It rechecks the live tenant-scoped file and receiver media declarations. Generated file provenance and delivery belong to file handoff. External materials require a separate receiver-specific egress grant and remain blocked while that source is unavailable.
