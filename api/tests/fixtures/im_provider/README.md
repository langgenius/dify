# IM provider response fixtures

`feishu_lark/sanitized_directory_user.json` and
`slack/sanitized_directory_user.json` are redacted user objects extracted from
real directory HTTP responses. Object keys, nesting, scalar types, booleans,
empty strings, and field presence are preserved; nonempty strings are replaced.
These are not unmodified captures.

Local source captures (not committed):

- Feishu: `temp/fixtures/feishu-025-directory-read.json`, captured 2026-09-20.
  The response includes `avatar_72`, `avatar_240`, `avatar_640`, and `avatar_origin`.
- Slack: `temp/fixtures/slack-005-directory-read.json`.
  The response includes `profile.image_24` through `profile.image_512`.

Unmodified HTTP envelopes contain credentials and personal data and remain local.


## Lark

Lark HTTP replay fixtures are owned by the corresponding unit tests. See
[the Lark fixture README](../../unit_tests/core/human_input_v2/im_provider/fixtures/lark/README.md)
for capture provenance and redaction details. Tests load the committed
`sanitized_protocol.json` in that directory.
