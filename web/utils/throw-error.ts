/**
 * Throws `error`.
 *
 * React Compiler skips any component or hook that has a `throw` statement inside a `try` block,
 * including inside its event handlers. Throwing from here lets those callers compile.
 */
export function throwError(error: unknown): never {
  throw error
}
