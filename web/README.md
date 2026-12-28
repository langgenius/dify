# Dify Frontend

This is a pure [Vite] + [React Router] SPA served in production by a lightweight [Hono] server (`web/server/`).

## Getting Started

### Run by source code

The required Node.js range is declared by the repository root `engines.node` field (enforced via `engineStrict`), and the pnpm version is pinned by `packageManager`. [Vite+] is also available for repository checks and tests; use its official documentation as the installation reference.

- [Node.js]
- [pnpm]

Run the following commands from the repository root.

First, install the dependencies:

```bash
pnpm install
```

Then, configure the environment variables.
Create `web/.env.local` and copy the contents from `web/.env.example`.
Modify the values of these environment variables according to your requirements:

```bash
cp web/.env.example web/.env.local
```

> [!IMPORTANT]
>
> 1. When the frontend and backend run on different subdomains, set `NEXT_PUBLIC_COOKIE_DOMAIN=1`. The frontend and backend must be under the same top-level domain in order to share authentication cookies.
> 1. Set `NEXT_PUBLIC_API_PREFIX` and `NEXT_PUBLIC_PUBLIC_API_PREFIX` to the correct backend API URL.

Finally, choose how to connect to the backend.

#### Local backend

Follow the [backend setup guide] to start middleware and the API separately. Then start only the frontend:

```bash
pnpm -C web dev
```

`./dev/start-web` installs workspace dependencies and starts the same frontend. The Dev Container `start-web` alias also starts only the frontend and pairs with `start-api`.

#### Remote backend through the proxy

Configure `DEV_PROXY_TARGET` and the other proxy targets in `web/.env.local`, then run this command from the repository root to start the Vite dev server and the API proxy together:

```bash
pnpm dev
```

This mode connects to a remote backend and does not start the local API. The local API and proxy both default to port `5001`; run only one on that port. Proxy environment variables are documented in `web/.env.example`; route ownership remains in `web/dev-proxy.config.ts`.

#### Open the frontend

Open <http://localhost:3000> with your browser to see the result.

You can start editing the files under `web/app` and `web/features`.
The page hot-updates as you edit files.

## Deploy

### Deploy on Node.js / Docker

First, build the client SPA (`web/dist/client`) and Hono server bundle (`web/dist/server/index.mjs`):

```bash
pnpm -C web run build
```

Optionally, compress the static files once instead of on every request. The Docker image build does this:

```bash
pnpm -C web run precompress
```

Then, start the production Hono server:

```bash
pnpm -C web run start
```

If you build the Docker image manually, use the repository root as the build context:

```bash
docker build -f web/Dockerfile -t dify-web .
```

To customize the bind host and port:

```bash
PORT=3001 HOSTNAME=0.0.0.0 pnpm -C web run start
```

### Deploy on Cloudflare Workers

Build the Cloudflare Worker bundle and static assets (`web/.cloudflare`):

```bash
pnpm -C web run build:cloudflare
```

## Lint Code

For VS Code, copy `.vscode/settings.example.json` to `.vscode/settings.json`, or merge it into your existing settings.

Then follow the [Lint Documentation] to lint the code.

## Test

We use [Vitest] and [React Testing Library] through Vite+. Run unit tests in `happy-dom` with:

```bash
cd web
vp test run --project unit
```

Select a project explicitly; bare `vp test` also runs Browser Mode. Use `vp` instead of the standalone `vitest` command. The [Frontend Testing Guide] owns test policy, Browser Mode admission, and diagnostic commands.

## Documentation

Visit <https://docs.dify.ai> to view the full documentation.

## Community

The Dify community can be found on [Discord community], where you can ask questions, voice ideas, and share your projects.

[Discord community]: https://discord.gg/5AEfbxcd9k
[Frontend Testing Guide]: ./docs/test.md
[Hono]: https://hono.dev
[Lint Documentation]: ./docs/lint.md
[Node.js]: https://nodejs.org
[React Router]: https://reactrouter.com
[React Testing Library]: https://testing-library.com/docs/react-testing-library/intro
[Vite+]: https://viteplus.dev
[Vite]: https://vite.dev
[Vitest]: https://vitest.dev
[backend setup guide]: ../api/README.md
[pnpm]: https://pnpm.io
