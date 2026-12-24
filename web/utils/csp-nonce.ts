export function getRuntimeCspNonce(): string | undefined {
  if (typeof document === 'undefined') return undefined
  const value = document.documentElement.dataset.cspNonce
  return value || undefined
}
