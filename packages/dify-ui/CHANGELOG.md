# @langgenius/dify-ui

## 0.2.0

- Shipped version-matched consumer Markdown documentation inside the npm package under `docs/` (starting at `docs/llms.txt`) for offline and coding-agent discovery.
- Added RTL support to `Toast` (logical viewport placement, swipe dismissal, and exit animations via `DirectionProvider`) and removed the physical `offset.right` prop on `Toaster`.
- Revealed picker `Clear` controls only on hover or `focus-visible` across `DatePicker`, `TimePicker`, and `DateTimePicker`.
- Migrated remaining internal context providers and consumers to React 19 context APIs.

## 0.1.1

- Every public component part and helper now has JSDoc, so editors show its contract on hover.
- Releases are published from GitHub Actions with npm provenance.

## 0.1.0

- First npm release of the Dify UI components, design tokens and Tailwind CSS v4 styles.
