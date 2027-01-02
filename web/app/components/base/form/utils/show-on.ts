import type { FormSchema } from '../types'

/** Whether every `show_on` condition of a field or option holds for the form's values. */
export function matchesShowOn(showOn: FormSchema['show_on'], values: Record<string, unknown>) {
  return !showOn?.some(({ variable, value }) => values[variable] !== value)
}
