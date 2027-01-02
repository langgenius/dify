# Design

Both API request builders register the already resolved Parent configuration and authorized upload references. The resulting private capability is signed for this use and binds to one actual Agent backend run. The inner operation handler also requires the existing Agent backend credential. The model-facing tools use opaque target and Call identities. Model arguments carry no caller scope, credential or transport destination.

The Agent runtime polls the selected Call at a bounded cadence. The durable delivery transaction uses the Parent and Call locks shared with supplements, terminal updates and stop. Ordered child messages remain available for history queries. The next undisclosed actionable request can satisfy a matching wait only while the Call is still able to receive a supplement. A simultaneous terminal supersedes pending action without deleting it.

Explicit wait and the natural before-model-request hook reference the same terminal offer. A run-local ledger prevents duplicate inclusion in model input. Delivery receipts reflect successful provider requests and are stored in private layer state. The API confirms consumption only after saving that run's session snapshot. Failure or cancellation closes the Parent without treating an unconfirmed offer as consumed.

The Call records the requested output shape. Shape failures retain the provider's result and message history while identifying a format failure separately from business content.
