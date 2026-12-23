# set webapp_access

## Contents

- [Modes](#modes)
- [Pick people](#pick-people)
- [Errors](#errors)

## Modes

Only on Dify Enterprise. A new app starts `private`.

- `private`: only the people and groups picked for this app.
- `private_all`: every member of this Dify.
- `sso_verified`: people outside it who sign in through SSO.
- `public`: anyone with the link.

`difyctl run` obeys the mode too, so the logged-in account must be let in for a smoke test.

## Pick people

`private` takes the two whole lists, and they replace the saved ones. Start from what describe shows:

```bash
difyctl describe webapp_access --app-id <app_id> --json
difyctl set webapp_access --app-id <app_id> --access-mode private --member-ids <id> --member-ids <id> --group-ids <id> --json
```

- Member ids come from `difyctl get workspace member`. Group ids come only from describe: a person adds a new group in Dify.
- For an empty list, send `[]` through `--input`.

## Errors

- `webapp_access_requires_ee`: this Dify is not Enterprise. Skip this.
- `webapp_public_access_disabled`: the server allows no public web apps. Offer the human `private_all` or `sso_verified`.
