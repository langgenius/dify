const TRANSACTION_TTL = 30 * 60 * 1000

export function storeWebAppLoginTransaction(key: string, verifier: string, redirectUrl: string) {
  // oxlint-disable-next-line no-restricted-globals -- The login transaction must survive a full-page redirect, so a refused write has to throw.
  sessionStorage.setItem(key, JSON.stringify({ verifier, redirectUrl, createdAt: Date.now() }))
}

export function removeWebAppLoginTransaction(key: string) {
  try {
    // oxlint-disable-next-line no-restricted-globals -- Uses the same native storage as the login transaction write.
    sessionStorage.removeItem(key)
  } catch {}
}

export function readWebAppLoginTransaction(key: string) {
  try {
    // oxlint-disable-next-line no-restricted-globals -- Uses the same native storage as the login transaction write.
    const value: unknown = JSON.parse(sessionStorage.getItem(key) || 'null')
    if (
      value &&
      typeof value === 'object' &&
      'verifier' in value &&
      typeof value.verifier === 'string' &&
      /^[\w-]{43}$/.test(value.verifier) &&
      'redirectUrl' in value &&
      typeof value.redirectUrl === 'string' &&
      'createdAt' in value &&
      typeof value.createdAt === 'number' &&
      Date.now() >= value.createdAt &&
      Date.now() - value.createdAt < TRANSACTION_TTL
    )
      return {
        verifier: value.verifier,
        redirectUrl: value.redirectUrl,
        createdAt: value.createdAt,
      }
  } catch {}
  removeWebAppLoginTransaction(key)
  return null
}

function base64Url(value: Uint8Array) {
  return btoa(String.fromCharCode(...value))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '')
}

export async function createWebAppLoginProof() {
  const verifier = base64Url(crypto.getRandomValues(new Uint8Array(32)))
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier))
  return { verifier, challenge: base64Url(new Uint8Array(digest)) }
}
