# Design

The draft editor uses the shared selector-based input fields for built-in Agent V2. The task and route parsers apply their respective runtime rules before the editor builds fields. Checkbox labels render the upstream node name and variable name with the same label as other input fields. The editor checks the full selector path when it has a complete draft value. For a draft summary or truncated preview, the server reads and validates the full draft value.

Before submitting visible fields, the built-in Agent form supplies an empty array for a blank optional file list. Draft-backed fields keep their server-side values. The existing debug loader can therefore retain its missing-input validation for referenced values.

The server maps task, route, and owned snapshot filter references to the shared selector format. The debug entry point normalizes older inputs before draft reads. Explicit nulls use the same input precedence as other values. The editor uses the existing run endpoint.

The frontend tests exercise the form model and submitted request. The backend tests exercise real draft lookup and Agent V2 node construction using an owned snapshot.
