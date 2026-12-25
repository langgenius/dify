export function getRuntimeCspNonce(): string | undefined {
  const value = document.documentElement.dataset.cspNonce
  return value || undefined
}
