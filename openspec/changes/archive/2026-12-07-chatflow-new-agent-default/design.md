# Design

Use the shared Agent V2 feature flag to filter the editor's node catalog. The catalog retains both node definitions for validation of saved graphs.

Remove the Chatflow flag from the public environment schema. The browser runtime attributes are derived from that schema, so older deployments can leave either retired variable set during an upgrade. The global Docker alias continues to supply the global flag.

Verify both editor modes with the global flag enabled and disabled in the node catalog tests. Exercise New Agent selection in the existing Chatflow browser scenario with the former flag absent from the runtime configuration.
