# @langgenius/dify-ui

This file owns the package boundary. Read the matching contract guide below directly; use the
[package index] when discovering available primitives, and the [documentation content] for usage
examples and component contracts.

## Package boundary

- Keep this an independent primitive package. Do not import from application packages or depend on
  routing, i18n, application state, schemas, data fetching, or business APIs.
- Keep package contracts and contributor guidance self-contained in this package and its
  documentation site (`packages/dify-ui-docs/content/`). Application docs and agent skills may
  reference these guides; these guides must not require Web docs or skills to define package
  behavior. The documentation site enforces the same boundary in [documentation site AGENTS.md].
- Prefer `@base-ui/react` when it owns the required headless behavior. Style primitives with `cva`,
  `cn`, and Dify design tokens. Keep one primitive per `src/<name>/` folder with colocated tests.
  A cohesive family may use `src/<family>/<primitive>/` public entrypoints,
  with family-shared implementation in `src/<family>/internal/`.
- Prefer Base UI data attributes for state styling and CSS variables for exposed dynamic values.
  Follow [Styling] for state callbacks; do not mirror primitive state in React solely to add classes.
- When an upstream API or selector contract is unclear, read the current official Base UI
  documentation and installed `@base-ui/react` declarations before coding.

## Contract owners

- Imports, exports, naming, public types, generics, and anatomy: [Public API authoring]
- Button and icon-only action behavior: [Button contract] and [Icon Button contract]
- Cross-component accessible-name and description choices: [Accessible names]
- Compound input behavior: [Input Group contract]
- Form structure, labels, and value ownership: [Forms]
- Picker choice and typed values: [Selection]
- Portals, presence, layering, and floating-surface semantics: [Overlays]
- State styling, callbacks, composition, Tailwind integration, theme, and border radius: [Styling]
- Package test ownership and setup: [Testing and development]

Component documentation is written on the component's page in the documentation site,
`packages/dify-ui-docs/content/components/<slug>/index.mdx`, not in a README beside the component.
The page holds the Dify-specific contract that types, JSDoc, and upstream documentation do not
express.

When a public part, prop, or export changes, update its types/JSDoc, affected documentation,
attributes and examples in the same change. Add or remove the corresponding page and navigation
metadata when an export is added or removed; run the docs tests and production build.

[Accessible names]: ../dify-ui-docs/content/guides/accessible-names/index.mdx
[Button contract]: ../dify-ui-docs/content/components/button/index.mdx
[Forms]: ../dify-ui-docs/content/guides/forms/index.mdx
[Icon Button contract]: ../dify-ui-docs/content/components/icon-button/index.mdx
[Input Group contract]: ../dify-ui-docs/content/components/input-group/index.mdx
[Overlays]: ../dify-ui-docs/content/guides/overlays/index.mdx
[Public API authoring]: ../dify-ui-docs/content/contributing/authoring/index.mdx
[Selection]: ../dify-ui-docs/content/guides/selection/index.mdx
[Styling]: ../dify-ui-docs/content/guides/styling/index.mdx
[Testing and development]: ../dify-ui-docs/content/contributing/testing/index.mdx
[documentation content]: ../dify-ui-docs/content
[package index]: README.md
[documentation site AGENTS.md]: ../dify-ui-docs/AGENTS.md
