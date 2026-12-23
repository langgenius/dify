export function getCreditBalanceStatus(
  remaining: number | null | undefined,
  limit: number | null | undefined,
): 'low' | 'exhausted' | undefined {
  if (remaining === 0) return 'exhausted'
  if (remaining != null && remaining > 0 && limit != null && remaining <= limit / 10) return 'low'
  return undefined
}
