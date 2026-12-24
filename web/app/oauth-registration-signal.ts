import {
  clearOAuthRegistrationSignal,
  readOAuthRegistrationSignal,
  storeOAuthRegistrationSignal,
} from './components/base/amplitude/registration-session-state'

const OAUTH_NEW_USER_PARAM = 'oauth_new_user'

/**
 * The OAuth callback says in the landing URL whether it created an account. Runs before the router
 * is created, so that no page, loader or link sees the marker. The page reports the registration,
 * because the analytics scripts only run once it is on screen, and a reload may come before that.
 */
export function captureOAuthRegistrationSignal() {
  const url = new URL(window.location.href)
  const marker = url.searchParams.get(OAUTH_NEW_USER_PARAM)
  if (marker === null) return

  url.searchParams.delete(OAUTH_NEW_USER_PARAM)
  if (marker === 'true') storeOAuthRegistrationSignal(url.search)
  else clearOAuthRegistrationSignal()
  window.history.replaceState(window.history.state, '', url)
}

/** The query of the landing URL if an account was created. Returns it once. */
export function takeOAuthRegistration() {
  const landingQuery = readOAuthRegistrationSignal()
  clearOAuthRegistrationSignal()
  return landingQuery === null ? null : new URLSearchParams(landingQuery)
}
