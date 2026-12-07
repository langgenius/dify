# Dify UI documentation

Treat the public package exports and component types/JSDoc as the API source of truth.
When a public part, prop, or export changes, update the affected page, API reference inputs,
attributes, examples and navigation metadata together. Remove obsolete pages and links.
Run the docs tests and production build to verify the generated documentation.

Place documentation pages at `content/<section>/<slug>/index.mdx`. Frontmatter titles
and the explicit page order in each `meta.json` are the navigation source of truth.
