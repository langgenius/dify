/**
 * Render persisted emoji icons; legacy Emoji Mart ids are normalized by the API.
 * App and Agent icons can hold more than an emoji; resolve those with `resolveAppIcon`.
 */
export function resolveEmoji(value?: string | null): string {
  if (!value) return '🤖'
  return value
}
