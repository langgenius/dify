# Bundle analysis in pull requests

The main CI calls **Web Bundle Analysis** when an input of the production bundle
changes, for both pull requests and merge queue entries. Changes limited to tests,
Markdown, or packages the Web app does not ship skip it. It builds the event's exact base
commit and the tested merge commit from `github.sha` in parallel. Only the merge
build runs the [unused translations check]; the base build, the E2E Web build, and
the image build skip it.

Static checks run alongside
the analysis workflow, and the existing **Web Style** required check succeeds only
when the static checks and any required analysis complete successfully. Main CI owns change detection and duplicate-run
skipping. Target-branch updates alone do not rerun PRs.

The official Rolldown `bundleAnalyzerPlugin` is added only to the client environment
through a temporary Vite config wrapper. Each revision keeps its own application
config and lockfile. The plugin is already bundled with the repository's Vite+
runtime through `vite/rolldown/experimental`; no separate analyzer dependency is
installed. The experimental schema is validated and unsupported data fails the
job instead of appearing as savings.

## Reading the report

The full comparison always appears in the Actions summary. Same-repository PRs
receive an updated comment only when the absolute gzip change reaches at least
5 KiB for all client JS, 1 KiB for client CSS, or 2 KiB for any entry present in
both revisions. Increases and decreases both qualify. Raw sizes, package
attribution, and added/removed entry boundaries do not independently trigger a
comment. A change in the [React Compiler results] also
triggers one. If a later run has neither, the existing report comment is removed to
avoid leaving stale results.

Merge queue runs receive the summary and artifacts without
a PR comment. Fork PRs receive the summary and artifacts without a
privileged build or comment token. Reports are informational: growth does not fail
the check; build, analysis, and reporting errors do.

- **All client JS:** actual bytes and per-file gzip of the chunks listed in the
  official analyzer. Includes dynamically imported chunks.
- **Client CSS:** CSS under `dist/client`, including files copied from `public`.
- **Entry static dependencies:** recursively follows static chunk edges, with
  shared chunks counted once within an entry. Application source paths identify
  entries independently of output hashes. Dynamic entries are measured when
  loaded; these are not full-page first-load measurements. Entries overlap and
  cannot be summed. The comment shows the 20 largest absolute gzip changes.
  Added/removed entry boundaries appear separately and are not treated as size
  changes from zero.
- **Package attribution:** groups module sizes from the official analyzer by npm
  package. This is attribution, not compressed output size; the comment shows the
  15 largest absolute changes.

This measures build output, not browser network timings. Compiler versions are recorded in both snapshots.

Both revisions upload the official JSON and Markdown reports, build logs, and
size snapshots for 14 days. The summary links to these artifacts; no local viewer
is required. We do not rely on Vite DevTools' incomplete static Session Compare.

See the [Rolldown analyzer documentation].

## React Compiler results

React Compiler silently skips a whole component or hook when it contains unsupported
syntax, such as `try`/`finally`. Its values are then recreated on every render, which
matters when code relies on one staying the same object. The same report therefore lists
the functions that a PR adds to, or removes from, those the compiler skips.

`web/scripts/react-compiler-report.ts` compiles all application code in `web/` and
`packages/dify-ui/src/`, with the compiler version that each revision installs. It matches
functions by file and name, and ignores functions that move to another file. A renamed
function appears as one added and one removed. The report does not show when a function
still compiles but caches a value less effectively.

To compare two revisions locally, run `collect` in a checkout of each:

```sh
node web/scripts/react-compiler-report.ts collect . /tmp/base-compiler.json
node web/scripts/react-compiler-report.ts collect . /tmp/merge-compiler.json
node web/scripts/react-compiler-report.ts compare /tmp/base-compiler.json /tmp/merge-compiler.json /tmp/report.md
```

`compare` appends to the report file.

## Local collection

The `instrument` command renames `vite.config.ts` and writes a temporary wrapper.
Use it only in a disposable checkout, as CI does:

```sh
node web/scripts/bundle-analysis.ts instrument web
pnpm --dir web exec vp build
node web/scripts/bundle-analysis.ts collect web "$(git rev-parse HEAD)" /tmp/current.json
node web/scripts/bundle-analysis.ts compare /tmp/base.json /tmp/current.json /tmp/report.md
```

## Keeping lazy code lazy

A lazy component can still have eager dependencies if shared utilities import
its SDK statically. Console analytics keeps its initialization state and event
helpers lightweight, loading Amplitude and session replay only after analytics
is enabled and consent is granted. Keep SDK imports in shared helpers type-only
and use the initialized client for events. When changing this boundary, verify
revocation and unmount during loading, concurrent initialization, and failure
recovery as well as entry static dependencies and total emitted bytes.

[React Compiler results]: #react-compiler-results
[Rolldown analyzer documentation]: https://rolldown.rs/builtin-plugins/bundle-analyzer
[unused translations check]: ../plugins/vite/i18n-analysis/README.md#skipping-the-analysis
