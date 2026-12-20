// Shared by the filter parts of the list primitives.

// Base UI marks the input `data-highlighted` while it holds the keyboard highlight, so the group
// keeps the focus ring then and drops it once the arrow keys move the highlight into the list. A
// popup is sized by its items, so the group keeps a minimum width for the input.
export const filterInputGroupClassName =
  'w-auto min-w-48 has-[>input:focus]:not-has-[>input[data-highlighted]]:outline-none'

// Base UI shows it only while the input has text and keeps it out of the accessibility tree and
// the tab order.
export const filterClearClassName =
  'flex size-5 shrink-0 items-center justify-center rounded-md text-text-tertiary outline-hidden hover:bg-state-base-hover hover:text-text-secondary'

export const filterEmptyClassName = 'px-3 py-2 system-sm-regular text-text-tertiary'

// The list owns the scrolling, so it shrinks inside the column popup. Filtering hides a group whose
// items all match out, so a separator between groups goes at the start of the later group and
// shows only while a visible group precedes it. A separator placed directly in the list is not
// managed. Inside a listbox a separator takes the `presentation` role, which no other direct child of
// a group has.
export const filterListClassName =
  'overscroll-contain [&>:not([hidden])~[role=group]:not([hidden])>:is([role=separator],[role=presentation])]:block [&>[role=group]>:is([role=separator],[role=presentation])]:hidden'
