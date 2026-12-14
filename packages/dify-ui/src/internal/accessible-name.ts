/**
 * Requires exactly one accessible-name source on components without visible text.
 */
export type AccessibleName =
  | {
      /**
       * Names the element for assistive technology.
       * Pass either this or `aria-labelledby`.
       */
      'aria-label': string
      'aria-labelledby'?: never
    }
  | {
      'aria-label'?: never
      /**
       * Identifies the element that names this one.
       * Pass either this or `aria-label`.
       */
      'aria-labelledby': string
    }
