# Hand-over phase

Start when every slice in `plan.md` is ticked. `<mode>` is `workflow` or `advanced_chat`.

## Contents

- [Steps](#steps)
- [Access](#access)
- [Close](#close)
- [`agent/standalone.md`](agent/standalone.md): what differs for a standalone Agent.
- [`check console_app release`](../operations/check-release.md), [`set webapp_access`](../operations/webapp-access.md) and [triggers](../operations/trigger.md): operations that need explaining.

## Steps

1. Run every acceptance case in the spec on the draft. Report pass or fail per requirement and per case, with your reasoning for each `judged` case.
2. Check the release with `difyctl check console_app release --app-id <app_id> --json`. Go on only when `ready` is true.
3. Stop at the human gate. Show in plain words: the `changes` against the published version, the `checks`, the acceptance results, the "Changes during build" list, and anything still open. Name what the check does not see from your own edits.
4. On a yes, publish. Show any `warning` in the result. Then confirm the row whose `id` is the result's `version_id` shows `current: true`:

   ```bash
   difyctl publish console_app --app-id <app_id> --json
   difyctl get console_app version --app-id <app_id> --json
   ```

5. Settle access, as below.
6. Smoke test the live app with one acceptance case per branch. Chatflow also takes `--query "<message>"`. For an app that a trigger starts, check its triggers instead.

   ```bash
   difyctl run console_app <mode> --app-id <app_id> --inputs '{"<var>": "<value>"}' --json
   ```

7. Close.

## Access

A new app starts with the web app and the Service API on. Ask the human about each. `--enabled=false` turns one off.

- **Web app:** `difyctl set webapp <mode> --app-id <app_id> --enabled`. When it stays on, give the human the `url` from `difyctl describe webapp <mode> --app-id <app_id>`.
- **Who may open it**, on Enterprise only: `difyctl set webapp_access`.
- **Service API** (needs an admin): `difyctl set service_api --app-id <app_id> --enabled`. While it is off, you can still change, test and publish the app, but `difyctl run` fails with `service_api_disabled`. Tell the human that first, and turn it off only after the smoke test.
- **Tracing**, only when the human asks: `difyctl set tracing`. `tracing_not_set_up` means a person must first enter that service's keys in Dify, on the app's **Monitoring** page.

## Close

Mark `plan.md` as published with the `version_id`, the date and the url. Delete `tmp/`, and anything you wrote outside the workspace. Keep `spec.md`, `plan.md` and `app/` for the next change. Delete `before/` only when the human says the change is good: it is the way back. Give the human a short summary that lists every change from the spec and plan, and when the human approved it.
