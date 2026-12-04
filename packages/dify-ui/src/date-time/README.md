# Date and time pickers

These three families share field anatomy, a focus-trapped popover and keyboard navigation. Choose
from the value's meaning; they do not accept free-form text or arbitrary collection values.

| Public subpath                         | Value / `onValueChange`                  | Native form value   | Selection commits |
| -------------------------------------- | ---------------------------------------- | ------------------- | ----------------- |
| `@langgenius/dify-ui/date-picker`      | `string \| null`, Gregorian `YYYY-MM-DD` | `YYYY-MM-DD`        | Selecting a day   |
| `@langgenius/dify-ui/time-picker`      | `string \| null`, 24-hour `HH:mm`        | `HH:mm`             | OK                |
| `@langgenius/dify-ui/date-time-picker` | `Date \| null`, an instant               | ISO 8601 UTC string | OK                |

`DateTimePicker` requires an IANA `timeZone` for display and editing. `TimePicker.timeZone` only
controls Now and the initial empty draft; it never converts a stored wall time. Date-only values
have no time zone. Parse API payloads and perform business conversions outside this package.
These fixed value models do not need generics. The public prop types own the complete API.

## Anatomy and labels

Each subpath exports its root, Label, Group, Trigger, Value, Icon, Clear, Content and
corresponding prop types. Use one family consistently:

```tsx
import {
  DatePicker,
  DatePickerClear,
  DatePickerContent,
  DatePickerGroup,
  DatePickerLabel,
  DatePickerTrigger,
} from '@langgenius/dify-ui/date-picker'

;<form>
  <DatePicker name="start" defaultValue="2025-01-15">
    <DatePickerLabel>Start date</DatePickerLabel>
    <DatePickerGroup>
      <DatePickerTrigger />
      <DatePickerClear aria-label="Clear start date" />
    </DatePickerGroup>
    <DatePickerContent />
  </DatePicker>
</form>
```

Provide an accessible name at the call site. Root has no labeling props and does not enforce
Label composition through its types. Prefer one visible Label with its text as children; it names
both Trigger and Content through `aria-labelledby`. Clicking plain label text focuses the actual
trigger without opening it. Links and controls inside a custom label keep their own behavior.
Picker Label shares Base UI Field's label association and state callbacks. Alternatively, use
`FieldLabel nativeLabel={false} render={<div />}`. Do not use native `label[for]` for the trigger:
native label activation can click its button.

For compact layouts, a Label with `className="sr-only"` shares one name without visible text.
Without a Label, name Trigger and Content explicitly using standard ARIA attributes:

```tsx
<DatePicker>
  <DatePickerTrigger aria-label="Start date" aria-describedby="start-help" />
  <DatePickerContent aria-label="Choose start date" />
</DatePicker>
```

External text can name both parts through `aria-labelledby`; click forwarding remains with its
owner. Explicit names override the automatic Label association. When a Trigger references label
text, its visible Value (including the empty placeholder) is appended to the name. An explicit
`aria-label` supplies the whole name and must include the visible Value text.
Trigger's `aria-describedby` is combined with required and validation feedback. Do not rely on
placeholder or selected text alone to identify the field.

Trigger is a native button and the field's only surface. Its default children contain Value and
Icon. If replacing those children, include exactly one Value; its render callback receives the
formatted committed text (or the placeholder), not the raw value. Put meaningful annotations such as
a time-zone suffix inside Value so they participate in the accessible name. End custom children with
Icon so Clear has its trailing place; other decorative icons stay `aria-hidden`.

Clear is a sibling of Trigger inside Group, never inside the Trigger button. Group owns the field's
width and hover scope; set width on Group and height or padding on Trigger. Clear takes the trailing
Icon's place while the pointer is over the field or focus is within it, and stays in place on
devices with a touch pointer. It
stays in the accessibility tree and Tab order whenever a value exists, and its hit area spans the
field's height at the trailing edge. It needs `aria-label` or `aria-labelledby` naming the field,
such as "Clear start date". A field without Clear needs no Group.

Content owns the portal, initial focus, calendar, columns and actions. Its props derive from the
Dify Popover content contract, excluding replacement children, `render` and `initialFocus`.
Use `className`/`style` for deliberate presentation overrides. Normal content keeps its natural
height, including the calendar's week count, and flips above or below its trigger. It does not
shrink itself on mobile. An explicit `maxHeight` opts into scrolling the body/columns while keeping
actions visible. A viewport too short for natural content needs a consumer layout decision.

## State and interaction

Use `defaultValue` for uncontrolled fields or `value` with `onValueChange` for controlled fields.
`null` means empty; clearing emits `null`. Do not switch controlledness during a field's lifetime.
`open`/`defaultOpen` follow the same ownership choice. `onOpenChange` details support `cancel()`.

`onValueChange(value, details)` receives Base UI event details. Reasons are `item-press` for a
selected day or OK, `clear-press` for Clear, and `reset` for a native form reset. The native event
is preserved; `trigger` identifies the clicked day, OK or Clear button. `details.cancel()` prevents
the value change and its follow-up focus/close action. It cancels only this picker's reset, not the
whole form reset; use the form's `onReset` and `event.preventDefault()` to cancel all controls.
Unchanged values do not emit duplicate callbacks. Open/close events remain Popover events; a
successful confirmation, Clear or reset closes through its `imperative-action` mechanism.

Time and date-time edits, including Now, stay in the open session until OK. Switching date/time
views preserves the draft. Close, Escape and outside press discard it; reopening starts from the
committed value. Changing the controlled value or time zone starts a fresh draft. Unchanged
confirmation does not emit a duplicate value change. In DatePicker, a day selection commits
immediately. The month/year selector only changes the displayed month when confirmed; it does not
select a date.

The calendar uses DayPicker's grid navigation. Adjacent-month dates remain selectable and, while
the popup remains open, switch the view to their month. `minDate`, `maxDate` and
`isDateUnavailable` restrict dates. Time availability is evaluated on the complete combination:
intermediate unavailable drafts remain navigable, but OK is disabled with an announced message.

Time and month/year columns use single-select listboxes with `aria-selected` and roving DOM focus.
Selection follows focus within the draft, not the committed field value:

- Up/Down move one option; Page Up/Down move five; Home/End reach the endpoints. Navigation clamps
  at the ends; no `loopFocus` API is exposed.
- Numeric locating accepts ASCII and localized digits. Month names also support typeahead.
- Tab moves between columns and actions, not every option. Tab and Shift+Tab wrap within the
  popup, keeping the selection session active until confirmation or dismissal. A visually hidden Close
  button lets screen-reader users dismiss the entire picker without adding a Tab stop. Cancel and
  Escape in month/year selection discard those edits and return to the calendar; Escape from the
  main picker dismisses. Keyboard dismissal restores trigger focus; outside press keeps
  focus on the clicked focusable control. The popup does not lock page scrolling.
- Hover does not select. Keyboard changes scroll immediately; pointer selection may scroll
  smoothly, respecting reduced motion. Wheel/touch scrolling updates the draft and aligns the
  nearest option at the top when it settles.

`hourCycle` selects 12-hour (default) or 24-hour display; stored wall time remains 24-hour.
TimePicker alone supports `minuteStep` (1, 5, 10, 15, 20 or 30; default 1). Now rounds down to that
step. DateTimePicker edits whole minutes, rejects nonexistent daylight-saving times, preserves an
unchanged instant (including a repeated time), and resolves an edited ambiguous time to the earlier
instant. Business rules can further restrict it through `isTimeUnavailable`.

## Localization and native forms

DatePicker and DateTimePicker accept DayPicker locale objects; TimePicker accepts Intl locale
identifiers. Locale controls formatting and digits, not the calendar system or serialized values.
Action labels and validation copy have English defaults; consumers translate `labels`, field and
clear labels, placeholders, `requiredLabel` and `validationMessage`. Direction comes from the
nearest `DirectionProvider`, independently of locale, and drives keyboard navigation and layout.
Pickers do not write `dir`: globally the portaled popup inherits `<html dir>`; for a local RTL
region, set `dir` on the wrapper and on the portaled content.

With `name`, the committed value participates in native FormData; an empty field submits `''`.
`form` can associate an external form. Required/invalid fields block native validated submission
and focus the first invalid trigger. Reset restores `defaultValue` and closes the popup; a
controlled owner must accept the reset callback. Disabled fields are omitted from submission;
read-only fields remain focusable, open for browsing and submit their value without allowing edits. With a surrounding `Field`, pickers also register with Base UI Form:

- `Field.name` takes precedence over the picker's `name`; otherwise the picker supplies the name.
- `Field.validate` receives the committed domain value (`string | null` or `Date | null`).
  `Form.onFormSubmit` receives the same serialized strings as native FormData, including `''` for
  an empty value. Use `Form` with `Field` to collect structured values; a native form needs neither.
- Field disabled state is inherited. Disabled inputs, including those in native disabled fieldsets,
  and inputs explicitly associated with another form are excluded from the contextual Form.
  Unassociated portalled inputs still participate in contextual Form and its reset, following Base UI.
- Filled and dirty follow committed values; DateTimePicker compares instants by timestamp. Moving
  focus between Trigger, Clear and the popup stays within the field. Clicking associated label text
  returns focus to Trigger without marking the field touched. Leaving it marks touched and
  runs onBlur validation; editing popup drafts does not run value validation or clear server errors.
- Native reset restores default values and clears field feedback after the reset is accepted.
  Required input validity remains available for the next submit.
- Changing a picker constraint message revalidates a field that has already been validated, or
  uses onChange validation. Untouched fields otherwise wait for their normal validation boundary.

The proxy input uses Base UI's visually hidden styles, `aria-hidden` and `tabIndex={-1}`. It remains
an input of type text so native constraint validation works, and redirects programmatic focus to
the visible trigger. It is not a second editable input or an autofill interface.

See [Forms] for the surrounding form boundary.

## Verification

Colocated browser unit tests own primary interaction flows, open-popup light/dark `axe-core` checks
for calendar, month/year, and time content, and regressions: label composition, controlled sessions,
date constraints, scroll interruption, sizing, localized input, and daylight-saving conversion. The
shared `__tests__/types.tsx` fixture checks public imports, inferred values, nullable callbacks, and
rejected configurations during type checking; it is not a runtime test. See [Testing] for commands
and ownership. Automated axe and Chromium tests do not replace physical touch and screen-reader
checks.

[Forms]: ../../docs/forms.md
[Testing]: ../../docs/testing.md
