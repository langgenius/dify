# difyctl skill

One agent skill for the difyctl CLI: `skills/difyctl/`. It uses the standard
Agent Skills layout. `SKILL.md` is the root; the docs it links to sit under
`references/`.

The difyctl binary carries a built-in copy. `difyctl install skills <dir>`
writes that copy into `<dir>`. `--from <folder>` installs a local folder with
the same layout instead. The same files install through the Vercel installer:
`npx skills add langgenius/dify --skill difyctl -g`.

## Changing the skill

Read [`AGENTS.md`](AGENTS.md) first. The tests in `cli/test/skills/` enforce its
rules on page length, contents and links.
