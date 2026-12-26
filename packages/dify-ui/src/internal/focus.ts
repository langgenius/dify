// Set the outline color and offset at rest so `transition-colors` does not animate the color in on
// focus and callers can override the offset with `-outline-offset-2` or a state-prefixed variant.
// Set `focus-visible:outline-solid` so base styles or caller overrides carrying `outline-hidden`
// (`--tw-outline-style: none`) do not suppress the indicator.
export const focusRingClassName =
  'outline-offset-0 outline-state-accent-solid focus-visible:outline-2 focus-visible:outline-solid'

export const insetFocusRingClassName =
  '-outline-offset-2 outline-state-accent-solid focus-visible:outline-2 focus-visible:outline-solid'

// Checked controls need a gap from their accent-colored fill.
export const checkedControlFocusClassName =
  'outline-offset-2 outline-state-accent-solid focus-visible:outline-2 focus-visible:outline-solid'
