# Design

`import.skill` keeps its operation ID, admission requirements, and response. The request model accepts one of the folder or archive file sources. Both sources use the existing multipart/transfer binding. The catalog advertises the ZIP as a single file field.

The controller reads the uploaded ZIP under the configured archive-size cap. The shared archive reader bounds file count and expanded bytes and reports unreadable ZIPs. Its file members enter the same path policy and bounded archive writer as a folder import. Duplicate ZIP paths remain visible to that policy. Both inputs reach the shared skill service, which checks skill content and owns draft creation, conflict detection, and publication boundaries.

Repacking costs an extra pass over ZIP entries. It makes one-request ZIP uploads follow the same folder import limits as transfer-backed ZIPs and keeps archive decoding at the transport boundary.
