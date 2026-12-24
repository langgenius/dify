const OAUTH_NEW_USER_PARAM = 'oauth_new_user'

let newUserQuery: URLSearchParams | null = null

/**
 * The OAuth callback says in the landing URL whether it created an account. Runs before the router
 * is created, so that no page, loader or link sees the marker. The page reports the registration,
 * because the analytics scripts only run once it is on screen.
 */
export function readOAuthRegistrationSignal() {
  const url = new URL(window.location.href)
  const marker = url.searchParams.get(OAUTH_NEW_USER_PARAM)
  if (marker === null) return

  url.searchParams.delete(OAUTH_NEW_USER_PARAM)
  newUserQuery = marker === 'true' ? url.searchParams : null
  window.history.replaceState(window.history.state, '', url)
}

/** The query of the landing URL if an account was created. Returns it once. */
export function takeOAuthRegistration() {
  const query = newUserQuery
  newUserQuery = null
  return query
}
