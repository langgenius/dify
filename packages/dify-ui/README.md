# @langgenius/dify-ui

Independent UI primitives, design tokens, CSS-first Tailwind styles, and the `cn()` utility for
Dify products.

Most interactive primitives are thin, opinionated wrappers around [Base UI] headless components.
Dify-authored primitives use semantic HTML, `cva`, `cn`, and Dify design tokens. Documentation lives
at [ui.langgenius.app].

## Usage

Inside the Dify monorepo, packages consume the source through the workspace protocol:

```jsonc
{
  "dependencies": {
    "@langgenius/dify-ui": "workspace:*",
  },
}
```

Other projects install the published package together with its peer dependencies:

```sh
pnpm add @langgenius/dify-ui @base-ui/react react react-dom tailwindcss
```

Import from a public subpath. The package intentionally has no root barrel:

```tsx
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Dialog, DialogContent, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'
import '@langgenius/dify-ui/styles.css'
```

Import `styles.css` once from the consumer's root stylesheet or entrypoint. Host applications also
need Tailwind `@source` scanning for the installed package, `data-theme="light"` or
`data-theme="dark"` on `<html>`, and `isolation: isolate` on the app root for portaled overlays —
see the [Installation guide] (or `docs/get-started/installation.md` in the published package).

## Primitives

Every primitive is published as a kebab-case subpath matching its page slug (for example,
`@langgenius/dify-ui/button`). Rather than duplicating the full catalog here, use the
single-source-of-truth index for the complete list of available primitives and utilities:

- **Published package**: `docs/llms.txt` (generated from the documentation site for the installed version)
- **Online**: [`llms.txt`][llms index] (`https://ui.langgenius.app/llms.txt`) or [ui.langgenius.app]
- **Monorepo**: [`packages/dify-ui-docs`][docs site] (under [Components] and [Utilities]) and `package.json#exports`

## Utilities

- `./styles.css` provides design tokens, theme variables, the `dark` variant, and shared utilities.
- `./csp-provider` exports Base UI `CSPProvider` to apply a `nonce` to inline `<style>` and `<script>` tags rendered by components, or disable inline `<style>` elements.
- `./direction-provider` exports Base UI `DirectionProvider` and `useDirection`. Set HTML `dir` as well for CSS layout; pickers propagate their resolved direction to their trigger and portaled content.
- Composition and React helper subpaths (such as `./cn`, `./merge-props`, and `./use-render`) are listed in `docs/llms.txt`, [`llms.txt`][llms index], and [Utilities].

## Documentation

The documentation site in [`packages/dify-ui-docs`][docs site] is the single source for usage,
component contracts, and contributor guidance. Its content lives in Markdown files:

| Section        | Content                                                                                   |
| -------------- | ----------------------------------------------------------------------------------------- |
| [Guides]       | Cross-component contracts: accessible names, forms, overlays, selection, and styling.     |
| [Components]   | One page per primitive: usage guidelines, anatomy, examples, keyboard, and API reference. |
| [Utilities]    | Composition and React utilities exported from public subpaths.                            |
| [Contributing] | Public API authoring and package testing for Dify UI maintainers.                         |

For AI assistants and external repositories, version-matched Markdown documentation ships inside the
published package under `docs/` — start with `node_modules/@langgenius/dify-ui/docs/llms.txt` and
read only the `.md` pages your task needs instead of inspecting `dist/`. Online, start with
[`llms.txt`][llms index] and append `.md` to any documentation URL (for example
`https://ui.langgenius.app/components/button.md`) to fetch its rendered Markdown with examples and
API tables, or use [`llms-full.txt`][llms full] for the full site in one file.

Upstream behavior remains owned by the [Base UI documentation].

## Contributing

[Package rules][component authoring rules] own the package boundary and contributor guidance.
For a known contract, go directly to its page in [Guides] or [Components].

[Base UI documentation]: https://base-ui.com/llms.txt
[Base UI]: https://base-ui.com/react
[Components]: https://github.com/langgenius/dify/tree/main/packages/dify-ui-docs/content/components
[Contributing]: https://github.com/langgenius/dify/tree/main/packages/dify-ui-docs/content/contributing
[Guides]: https://github.com/langgenius/dify/tree/main/packages/dify-ui-docs/content/guides
[Installation guide]: https://ui.langgenius.app/get-started/installation
[Utilities]: https://github.com/langgenius/dify/tree/main/packages/dify-ui-docs/content/utilities
[component authoring rules]: https://github.com/langgenius/dify/blob/main/packages/dify-ui/AGENTS.md
[docs site]: https://github.com/langgenius/dify/tree/main/packages/dify-ui-docs
[llms full]: https://ui.langgenius.app/llms-full.txt
[llms index]: https://ui.langgenius.app/llms.txt
[ui.langgenius.app]: https://ui.langgenius.app
