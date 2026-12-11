# @langgenius/dify-ui

## 0.3.0

- **Breaking**: Extracted `SelectIcon` from `SelectTrigger` and moved built-in text truncation onto `SelectValue`; render `<SelectIcon />` inside `<SelectTrigger>` for the default trailing chevron.
- Added the `Badge` primitive (`@langgenius/dify-ui/badge`) and `useTimeout` utility (`@langgenius/dify-ui/use-timeout`).
- Added localized accessible labels support to `Toaster` via the `labels` prop (`ToastLabels`).
- Always show picker `Clear` controls in place of the trailing icon when a value is set and editable, and added built-in truncation to `DatePickerValue`, `TimePickerValue`, and `DateTimePickerValue`.
- Aligned `AutocompleteIcon` and `ComboboxIcon` states with `SelectIcon`, mirrored the `Alert` halo gradient in RTL, and aligned the `focus-visible` contrast separator on primary `IconButton` variants.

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
