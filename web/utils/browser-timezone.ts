/** Apart from `timezone.ts`, so pages that need only this do not download the list of timezones. */
export const getBrowserTimezone = () => {
  if (typeof Intl === 'undefined') return undefined

  return new Intl.DateTimeFormat().resolvedOptions().timeZone || undefined
}
