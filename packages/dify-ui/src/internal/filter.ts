// Shared by the filter parts of Menu and Select.

// The ring gives way once the keyboard highlight moves from the input into the list.
export const filterInputGroupClassName =
  'w-auto min-w-48 has-[>input:focus]:not-has-[>input[data-highlighted]]:outline-none'

export const filterClearClassName =
  'flex size-5 shrink-0 items-center justify-center rounded-md text-text-tertiary outline-hidden hover:bg-state-base-hover hover:text-text-secondary'

export const filterEmptyClassName = 'px-3 py-2 system-sm-regular text-text-tertiary'
