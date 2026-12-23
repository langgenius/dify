# Hand-over phase

Start when every slice in `plan.md` is ticked. `<mode>` is `workflow` or `advanced_chat`. For a standalone Agent, go through the same steps with the differences at the end.

1. Run every acceptance case in the spec on the draft. Report pass or fail per requirement and per case, with your reasoning for each `judged` case.
2. Check the release, after the acceptance run so `tested` covers the current draft:

   ```bash
   difyctl check console_app release --app-id <app_id> --json
   ```

   Fix every item in `issues`. If `tested` fails, run the draft again. Go on only when `ready` is true. It means the last test ended without an error; it does not read the outputs, and an earlier case that failed does not show. A tool that returned an error as text is a fault: tell the human before you ask to publish.

3. Stop at the human gate. Show in plain words: the `changes` against the published version (`agent_binding` in `fields` means an Agent's own settings changed, but not which; it never lists changed variables. Name both from your own edits. For a standalone Agent it can also mean only that the Agent was published again since: the live app already runs that version), the `checks`, the acceptance results, the "Changes during build" list, and anything still open.
4. On a yes, publish. Show any `warning` in the result. Then confirm the row whose `id` is the result's `version_id` shows `current: true`:

   ```bash
   difyctl publish console_app --app-id <app_id> --json
   difyctl get console_app version --app-id <app_id> --json
   ```

5. Settle access. A new app starts with the web app and the Service API on. Ask the human about each one. `--enabled=false` turns a setting off.
   - Web app. When it stays on, give the human the `url` from `difyctl describe webapp <mode> --app-id <app_id>`. To change it:

     ```bash
     difyctl set webapp <mode> --app-id <app_id> --enabled --json
     ```

   - Service API (needs an admin). Warn the human first what turning it off costs (see Limits in `build-workflow.md`), and note the app id. If the human wants it off, record that and turn it off after the smoke test in step 6: `difyctl run` fails with `service_api_disabled` while it is off.

     ```bash
     difyctl set service_api --app-id <app_id> --enabled --json
     ```

   - Who may open the web app. `webapp_access_requires_ee` means this Dify is not Enterprise: skip this. On Enterprise, a new app starts `private`: only the people and groups picked for it can open it. `difyctl describe webapp_access --app-id <app_id>` shows them. To pick people, pass `--access-mode private` with everyone who should get in: `--member-ids <id>` and `--group-ids <id>`, once per id. The two lists replace the saved ones, so start from what `describe` shows. Member ids come from `difyctl get workspace member`. Group ids come only from `describe`: a person adds a new group in Dify. For an empty list, pass the input as JSON with `[]`. The other modes are `public`, `private_all` and `sso_verified`. `difyctl run` obeys this too, so the logged-in account must be allowed for the smoke test. `public` exits 4 with `webapp_public_access_disabled` when the server disables public web apps; offer the human `private_all` or `sso_verified`.

     ```bash
     difyctl set webapp_access --app-id <app_id> --access-mode <access_mode> --json
     ```

   - Tracing, only when the human asks. `difyctl set tracing --app-id <app_id> --enabled --tracing-provider <name>` turns it on. `tracing_not_set_up` means a person must first enter that service's keys in Dify, on the app's **Monitoring** page.

6. Smoke test the live app with one acceptance case per branch. Chatflow also takes `--query "<message>"`.

   ```bash
   difyctl run console_app <mode> --app-id <app_id> --inputs '{"<var>": "<value>"}' --json
   ```

   Then, if the human chose to turn the Service API off in step 5, turn it off now with `--enabled=false`.

   A workflow that a trigger starts can't be run from here. Check that `difyctl get console_app trigger --app-id <app_id>` says `enabled` for each one. For a webhook step, give the human the `url` from `difyctl describe console_app webhook --app-id <app_id> --node-id <step id>`; whoever has it can start the app. To stop or start a trigger: `difyctl set console_app trigger --app-id <app_id> --trigger-id <id> --enabled=false`.

7. Close. Mark `plan.md` as published with the `version_id`, the date and the url. Delete `tmp/`, and anything you wrote outside the workspace. Keep `spec.md`, `plan.md` and `app/` for the next change. Delete `before/` only when the human says the change is good: it is the way back. Give the human a short summary that lists every change from the spec and plan, and when the human approved it.

## Standalone Agent

- Step 1: where drafts can't be tested (`agent_preview_unavailable`), run the cases on the live Agent after step 4.
- Step 2: there is no release check. Check the folder once more: `valid` must be true, `changes` empty, and no `not_publishable` issue.
- Step 4: publish with a note. The first time, this also turns on its web page and its Service API: tell the human before the yes.

  ```bash
  difyctl publish roster_agent --app-id <app_id> --version-note "<what changed>" --json
  ```

- Step 4: the publish answer has the new version, and `difyctl describe roster_agent --app-id <app_id>` says `draft_is_live: true`. An Agent's first publish is version 2. `difyctl get roster_agent version` lists the versions; `difyctl restore roster_agent version` copies one into the draft, and you publish again to make it live. The draft keeps its shared skills: check `difyctl get roster_agent skill` before you publish.
- Step 5: use `difyctl describe webapp agent`, `difyctl set webapp agent`, `difyctl set service_api agent`, `difyctl set webapp_access agent` and `difyctl set tracing agent` with the same flags.
- Step 6: `difyctl run roster_agent --app-id <app_id> --query "<message>" --json`. To continue the conversation, pass its `conversation_id`.
