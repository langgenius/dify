# @langgenius/dify-ui

## 0.5.1

- Added `TextLink` (`@langgenius/dify-ui/text-link`), a styled navigation link with `underline` modes (`always` for prose and `hover` for standalone links), `render` router composition, `rel` hardening, new-tab screen-reader hints and an external arrow.
- Added `CSPProvider` (`@langgenius/dify-ui/csp-provider`) to pass a CSP `nonce` to Base UI inline `<style>` and `<script>` tags, or disable inline `<style>` elements.
- Kept `MenuContent` at least as wide as its trigger so menus no longer shrink narrower than the button that opened them.
- Updated the packaged docs under `docs/` with `TextLink` and `CSPProvider` pages, updated `Infotip`, `Popover` and `PreviewCard` link examples, revised `Skeleton` guidance and removed the `SpinnerIcon` inside `IconButton` example.

## 0.5.0

- **Breaking**: `DialogContent` and `AlertDialogContent` no longer take `backdropProps`. Compose `DialogPortal`, `DialogBackdrop` and `DialogPopup` for a custom backdrop.
- **Breaking**: `CheckboxSkeleton`, `RadioSkeleton`, `SwitchSkeleton`, `StatusDotSkeleton` and `PaginationSkeleton` are always hidden from assistive technology and no longer take `children`, `style`, `role`, `tabIndex` or ARIA props. Size them with `className`, and name the loading region instead. The checkbox, radio and switch skeletons render a `<span>` instead of a `<div>`, and `PaginationSkeleton` no longer takes `render`.
- **Breaking**: `SheetContent` wraps its children in one element, so `gap-*` in its `className` no longer spaces them. Put the gap on an element of your own inside it.
- Added `Skeleton` and `SkeletonText` (`@langgenius/dify-ui/skeleton`), loading placeholders for a shape and for a line of text. The other skeletons are built on them and share their color and delayed pulse.
- A `Sheet` opened from inside another on the same side stacks on top of it, and the sheets underneath step back to show an even edge.
- Nested modal overlays decide for themselves whether to draw a backdrop: they share the one below inside `DialogContent`, `AlertDialogContent`, and a modal `SheetContent` or `DrawerPopup`, and draw their own elsewhere, such as inside a bare `DialogPopup`. Most `forceRender` overrides can go.
- A parent dialog or sheet dims more while a dialog is open on top of it, and no longer turns lighter in dark mode.
- Fixed a thin line at the docked edge of a `Drawer` while dragging it past its open position.
- Updated the packaged docs under `docs/` with a `Skeleton` page, nested `Dialog` and `Sheet` examples, `Drawer` snap points and shorter component guidelines.

## 0.4.0

- **Breaking**: Requires `@base-ui/react` `~1.10.0`.
- **Breaking**: `size` takes `sm`, `md` and `lg` instead of `small`, `medium` and `large` on `Button`, `SelectTrigger`, `Textarea`, `Spinner`, `ProgressCircle`, `StatusDot` and the `Combobox`, `Autocomplete` and `NumberField` groups.
- **Breaking**: Set `size` once on `ComboboxInputGroup`, `AutocompleteInputGroup` or `NumberFieldGroup`; the parts inside no longer take it. `MenuInputGroup` no longer takes `size`.
- **Breaking**: `Combobox` serves an input that opens the list, with or without chips, and an inline list. Use the filterable `Select` when a button opens the list. `ComboboxInputTrigger` is now `ComboboxTrigger`, and `ComboboxLabel`, `ComboboxIcon`, `ComboboxRow`, `AutocompleteIcon` and `AutocompleteItemIndicator` are removed. `ComboboxItemIndicator` always draws the check.
- **Breaking**: `PasswordField` wraps the Base UI Password Field; put `PasswordFieldInput` and `PasswordFieldToggle` inside the new `PasswordFieldGroup`.
- **Breaking**: The date and time pickers need the optional peers `@date-fns/tz` and, except `TimePicker`, `@daypicker/react`, which are no longer installed with the package.
- **Breaking**: `DialogContent` throws inside a non-modal `Dialog`; compose `DialogPortal` and `DialogPopup` there. `DialogPopup` no longer animates itself.
- Added `Sheet` (`@langgenius/dify-ui/sheet`), a panel at a screen edge.
- Added filtering to `Select` with `SelectFilterProvider`, `SelectInputGroup`, `SelectInput`, `SelectClear`, `SelectEmpty` and `useSelectFilter`.
- Added `sm`, `md` and `lg` sizes to `Input`, `InputGroup` and `PasswordFieldGroup`, `sm` to `NumberFieldGroup`, and `InputGroupButton` for icon actions in an input group.
- Unified the look and states of `ComboboxChip`, and added `ComboboxChipText`, which truncates long values.
- `Drawer` covers overscroll behind its docked edge, reserves the bottom safe area, lets the page stay interactive with `modal={false}` and finishes a swipe at the swipe's speed.
- Modal overlays opened from a non-modal one dim the page, floating popups stay within the viewport width, and browser autofill colors the whole input group.
- Popups settle and close faster, and `Spinner` animates faster without a startup delay.

## 0.3.1

- Made `focus-visible` indicators visible on accent-filled surfaces (`Button`, `DatePicker` calendar cells), suppressed hover backgrounds on disabled ghost `Button` and `IconButton` variants, and fixed the disabled destructive button border.
- Replaced slow `:has()` selectors in `InputGroup` and `Menu` with faster selectors and raised the `tailwindcss` peer dependency floor to `^4.3.4`.
- Aligned `Infotip` hover delay with Base UI overlay defaults and refreshed bundled icon styles.
- Updated packaged consumer documentation and demos under `docs/` (`FileDrop` accessibility guidance, `RadioGroup`/`Checkbox` alignment, `Combobox`/`Autocomplete` input triggers, and `ContextMenu` examples).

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
