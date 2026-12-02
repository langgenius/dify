# Keyboard Commands

Use TanStack Hotkeys for application commands. Keep registration, business actions, and
availability with the feature owner; keep text editing, widget navigation, and dismissal with
their existing editor or Dify UI primitive. Do not add a generic shortcut wrapper.

The official [React guide] owns library options, [defaults], [formatting], and [scopes]. This
document covers Dify's integration contracts and non-obvious edge cases.

## Ownership and registration

- Keep bindings as local constants by default (typed with `satisfies HotkeyChord` or the relevant
  library type) and share the same constant between registration and display.
- Invoke the feature's real action (including validation and permission checks); for form
  submissions, call `event.currentTarget.requestSubmit()`.
- Use `enabled` when an unavailable command should release the key. If the browser default must
  still be suppressed while unavailable, keep registration enabled and guard inside the callback.
- Scope commands belonging to a mounted surface (popup, canvas, panel) to that owner's element
  `ref` rather than the document.
- [Character shortcuts] (including Shift + character) must be disableable, remappable to include
  a non-character key, or limited to focus within their owning component.

## Display and SSR

- Render keycaps via `useFormatForDisplay()` with Dify UI `Kbd` / `KbdGroup`.
- The root `HotkeysProvider` supplies the request-detected platform through hydration; do not add
  per-component platform detection or prop-drilling.
- `aria-keyshortcuts` must use canonical names (`Meta+K`, `Control+K` — e.g. via
  `formatHotkey(parseHotkey(...))`), never glyphs or `Mod`.

## Scopes and event consumption

- Use `exclusive` on a scoped `HotkeysProvider` when a modal surface must suspend background
  application commands. Mount it with the interactive content, not a permanent root; hidden
  retained content must explicitly manage `enabled`.
- When an owner must conditionally claim an event, set `preventDefault: false` and
  `stopPropagation: false`, check `defaultPrevented` first, consume accepted events (including
  repeats), and leave `requireReset` unset so its latch cannot bypass repeat consumption.
- Avoid `capture: true` as a general fix; element-target hotkeys already run after React child
  handlers.
- Keep IME composition guards for custom Enter/Escape submission or dismissal—library composition
  filtering does not cover those named keys.

## Verification

Follow [Web testing]. Verify affected scopes, availability, child priority, IME flags, repeats,
and both platform modifiers (`mac` and `windows`/`linux`) for binding or display changes.

[Character shortcuts]: https://www.w3.org/WAI/WCAG22/Understanding/character-key-shortcuts.html
[React guide]: https://tanstack.com/hotkeys/latest/docs/framework/react/guides/hotkeys
[Web testing]: test.md
[defaults]: https://tanstack.com/hotkeys/latest/docs/guides/sensible-defaults
[formatting]: https://tanstack.com/hotkeys/latest/docs/framework/react/guides/formatting-display
[scopes]: https://tanstack.com/hotkeys/latest/docs/framework/react/guides/hotkeys-provider-and-scopes
