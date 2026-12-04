# Spec Delta

## MODIFIED Requirements

### Requirement: Report failures with stable machine fields

A CLI error SHALL print one error envelope to stderr in JSON mode (or its human-readable rendering in text mode) with a stable machine `code`, preserving the server's canonical error body under `server` when a server error is present, and SHALL exit with a stable code.

#### Scenario: Envelope shape and codes

- **GIVEN** any failure
- **THEN** stderr carries `{"error": {code, message, hint?, details?, schema?, http_status?, method?, url?, raw_response?, server?}}` where `code` is one of `not_logged_in`, `auth_expired`, `access_denied`, `usage_invalid_flag`, `usage_missing_arg`, `input_invalid`, `config_invalid_key`, `config_invalid_value`, `catalog_unavailable`, `unknown_op`, `network_connection`, `rate_limited`, `server_error`, `keyring_unavailable`, `skill_missing`, `upgrade_unavailable`, `upgrade_integrity`, `unknown`, and a server's canonical error body is preserved under `server` with its `code`, `message`, `hint`, `hints` and `details`, its hints rendering as actionable next lines naming the operation to run

#### Scenario: Exit code mapping

- **GIVEN** failures of each class
- **THEN** exit codes are stable: 0 success, 1 generic error, 2 usage or input error, 4 not logged in or forbidden, 6 catalog unavailable or unknown operation, 7 rate limited — letting a wrapper distinguish retry-later from hard failure

#### Scenario: HTTP failure mapping

- **GIVEN** an operation request the server rejects
- **WHEN** the error prints
- **THEN** 401 maps to `auth_expired` with a login hint, 403 to `access_denied` with a permission fallback hint when the server sent none, 429 to `rate_limited`, any other status to `server_error`; the envelope carries `http_status`, `method` and `url`; network failures report `network_connection` naming method and URL; the raw server response is dropped from the JSON form unless `--verbose`, and bearer tokens are redacted wherever it appears

```json
{
  "error": {
    "code": "server_error",
    "message": "The widget does not exist.",
    "http_status": 404,
    "method": "GET",
    "url": "https://dify.example.com/openapi/v1/widgets/w-1",
    "server": { "code": "not_found", "message": "The widget does not exist.", "status": 404 }
  }
}
```

#### Scenario: Exit code for a validation rejection

- **GIVEN** input missing a required field
- **WHEN** the command fails local validation
- **THEN** the envelope `code` is `input_invalid`, details carry the violations, and the exit code is 2
