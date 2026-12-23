// Docs links, heading anchors, and chrome links use a 2px offset so the outline clears underlines.
// Set `focus-visible:outline-solid` so `outline-hidden` on a base or caller class does not hide it.
const focusRingClassName =
  'outline-offset-2 outline-state-accent-solid focus-visible:outline-2 focus-visible:outline-solid'

const insetFocusRingClassName =
  '-outline-offset-2 outline-state-accent-solid focus-visible:outline-2 focus-visible:outline-solid'

export { focusRingClassName, insetFocusRingClassName }
