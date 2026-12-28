# Theme

This feature owns the color theme contract (`index.html` applies the initial theme before React mounts).

- `theme.ts`: the `ThemePreference` and `ResolvedTheme` types and the shared option list.
- `provider.tsx`: the provider configuration.
- `hooks.ts`: `useThemePreference` returns the user's choice and is for theme controls. `useResolvedTheme` returns the light or dark value in effect and is only for values that must leave CSS.
- `theme-selector.tsx`: a standalone theme menu.

Styling follows the [Dify UI theme guide].

Theme copy lives in the `common` namespace.

[Dify UI theme guide]: ../../../packages/dify-ui-docs/content/guides/styling/index.mdx#theme
