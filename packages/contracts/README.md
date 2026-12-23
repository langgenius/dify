# @dify/contracts

API types, Zod schemas and oRPC contracts for Dify's frontend packages. The modules under
`api/*`, `enterprise/*` and `enterprise-app-deploy/*` are **rendered from the backend's OpenAPI
schemas and never written to the repository**. Import them as before:

```ts
import type { TagResponse } from '@dify/contracts/api/console/tags/types.gen'
import { zTagResponse } from '@dify/contracts/api/console/tags/zod.gen'
```

`marketplace.ts` and `sso.ts` are maintained by hand.

## Requirements

Rendering the Community schemas imports the backend code, so it needs the Python environment but no
running API or database:

```sh
uv sync --project api
```

The first render takes about 13 seconds, because one backend export provides every Community surface. Results are cached by content in
`node_modules/.cache/contracts`; the cache is safe to delete. After a backend change, the documents
are exported again, but only those of changed Console segments and other surfaces are rendered. A build without Python can set
`DIFY_OPENAPI_DOCUMENTS` to a file written by:

```sh
uv run --project api python api/dev/export_contract_documents.py > documents.json
```

`web/Dockerfile` does this in its `schemas` stage.

After a backend change, editors and the development server start with the previous contracts and
render the current ones in the background. They update only if the contracts differ, and keep the
previous ones if the backend fails to load. Command-line type checks, builds and tests always wait for
the current contracts, and so does everything on a checkout that has not rendered any yet.

## How modules are served

| Consumer   | Entry                                                            |
| ---------- | ---------------------------------------------------------------- |
| TypeScript | `surfaces/*.openapi-types`, through the [OpenAPI content mapper] |
| Vite       | `contracts()` from `@dify/contracts/vite`                        |
| Node.js    | `node --import @dify/contracts/register app.ts`                  |

A TypeScript project lists the surfaces in its `contentMappers` options and passes
`--runExternalCode`; see [web/tsconfig.json](../../web/tsconfig.json). Each surface has two files:
`<surface>.openapi-types` holds every type once, and `<surface>-modules.openapi-types` declares which
names each module offers. The first file exports names such as `'#Pet'`, so editors only suggest imports
from the public modules. Importing a name from the wrong segment is therefore a type error. The
declarations are global, so the project also needs `"moduleDetection": "auto"`.

When a type is wrong, fix the backend schema. There is nothing to regenerate or commit.

## Reviewing contract changes

CI compares the OpenAPI documents of a pull request that changes the backend with those of its base,
and comments with the differences. To compare two exports locally:

```sh
node packages/contracts/scripts/compare-openapi-documents.ts before.json after.json report.md
```

"Potentially breaking" depends on the direction: a new required property matters in a request, and a
property that became optional matters in a response. Enterprise snapshots are not compared.

## Enterprise snapshots

`generated/enterprise*/openapi.gen.json` are the only tracked specifications, because this
repository cannot read the private Enterprise sources. Refresh them from a matching checkout:

```sh
DIFY_ENTERPRISE_SERVER=/path/to/dify-enterprise/server pnpm -C packages/contracts gen-enterprise-contract
DIFY_ENTERPRISE_SERVER=/path/to/dify-enterprise/server pnpm -C packages/contracts gen-enterprise-app-deploy-contract
```

[OpenAPI content mapper]: ../openapi-content-mapper/README.md
