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

Import `styles.css` once from the consumer's root stylesheet or entrypoint.

## Primitives

| Category         | Public subpaths                                                                                                                                                                                          |
| ---------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Actions          | `./button`, `./icon-button`, `./toggle`                                                                                                                                                                  |
| Controls         | `./segmented-control`                                                                                                                                                                                    |
| Display          | `./collapsible`, `./kbd`                                                                                                                                                                                 |
| Feedback         | `./alert`, `./meter`, `./progress`, `./spinner`, `./status-dot`, `./toast`                                                                                                                               |
| Form             | `./form`, `./field`, `./fieldset`, `./input`, `./input-group`, `./password-field`, `./textarea`, `./checkbox`, `./checkbox-group`, `./radio-group`, `./number-field`, `./select`, `./slider`, `./switch` |
| Layout           | `./scroll-area`, `./separator`                                                                                                                                                                           |
| Media            | `./avatar`                                                                                                                                                                                               |
| Navigation       | `./breadcrumb`, `./file-tree`, `./pagination`, `./tabs`                                                                                                                                                  |
| Overlay and menu | `./alert-dialog`, `./coachmark`, `./context-menu`, `./dialog`, `./drawer`, `./menu`, `./infotip`, `./popover`, `./preview-card`, `./tooltip`                                                             |
| Search and pick  | `./autocomplete`, `./combobox`, `./select`, `./date-picker`, `./time-picker`, `./date-time-picker`, `./file-drop`                                                                                        |

Utilities:

- `./direction-provider` exports Base UI `DirectionProvider` and `useDirection`. Set HTML `dir` as well for CSS layout; pickers propagate their resolved direction to their trigger and portaled content.
- `./cn`, `./merge-props`, `./use-render`, `./use-merged-refs`, `./use-ref-with-init`, and `./use-media-query` export composition and React utilities. Each has a page under [Utilities].
- `./styles.css` provides design tokens, theme variables, the `dark` variant, and shared utilities.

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
[Utilities]: https://github.com/langgenius/dify/tree/main/packages/dify-ui-docs/content/utilities
[component authoring rules]: https://github.com/langgenius/dify/blob/main/packages/dify-ui/AGENTS.md
[docs site]: https://github.com/langgenius/dify/tree/main/packages/dify-ui-docs
[llms full]: https://ui.langgenius.app/llms-full.txt
[llms index]: https://ui.langgenius.app/llms.txt
[ui.langgenius.app]: https://ui.langgenius.app
