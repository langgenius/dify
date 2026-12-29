# Apps that a trigger starts

## Contents

- [Test the draft](#test-the-draft)
- [After publishing](#after-publishing)

## Test the draft

Test the draft with `difyctl test console_app workflow`; its `inputs` stand in for the event:

- webhook: `{"webhook_data": {"headers": {...}, "query_params": {...}, "body": {...}}}`
- plugin trigger: the event's fields
- schedule: none

## After publishing

Publishing turns every trigger on at once: tell the human before the yes. The published app can't be run from here. Check instead that every row of `difyctl get console_app trigger --app-id <app_id>` says `enabled`.

- To stop or start one: `difyctl set console_app trigger --app-id <app_id> --trigger-id <id> --enabled=false`.
- For a webhook step, give the human the `url` from `difyctl describe console_app webhook --app-id <app_id> --node-id <step id>`. Whoever has it can start the app. It answers 404 while the trigger is off.
- To see what a trigger started: `difyctl get run --app-id <app_id> --triggered-from webhook`, or `schedule` or `plugin`.
- Nothing here says when a schedule runs next. Work it out from its `cron_expression` and `timezone`.
