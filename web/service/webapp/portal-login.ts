import { isNumber } from 'es-toolkit/predicate'
import { getMyAppsConsoleTheme } from '@/features/theme/theme'
import {
  removeWebAppBasePath,
  WEBAPP_PORTAL_LOGIN_CODE,
  withWebAppPortalLoginCode,
} from '@/service/webapp-address'
import {
  captureWebAppAuthSession,
  startWebAppAccountSession,
  webAppLogout,
} from '@/service/webapp-auth'
import { createLocalStorageItem } from '@/utils/storage'
import { basePath } from '@/utils/var'
import { webAppClient } from './index'
import {
  createWebAppLoginProof,
  readWebAppLoginTransaction,
  removeWebAppLoginTransaction,
  storeWebAppLoginTransaction,
} from './login-transaction'

const PORTAL_LOGIN_STORAGE_KEY = 'webapp-portal-login'
// Visited apps opens a new tab. Keep logout intent on the Web App origin, separate from
// the tab's PKCE verifier and the Console session, which may be on another origin.
const portalLogoutTime = createLocalStorageItem('webapp-portal-logout', { is: isNumber })

export function isWebAppPortalSignedOut() {
  return portalLogoutTime.get() !== null
}

let pendingLogin:
  | { id: symbol; location: string; signingOut: boolean; promise: Promise<void> }
  | undefined
let pendingExchange: { location: string; promise: Promise<string> } | undefined

function openPortalSignIn(returnPath: string, signingOut: boolean) {
  const location = window.location.href
  if (pendingLogin?.location === location && (!signingOut || pendingLogin.signingOut))
    return pendingLogin.promise
  const id = Symbol('portal sign-in navigation')
  const isCurrentSession = captureWebAppAuthSession()
  const assertCurrentNavigation = () => {
    if (pendingLogin?.id !== id || window.location.href !== location)
      throw new DOMException('The Web App login changed.', 'AbortError')
  }
  const promise = (async () => {
    const [features, proof] = await Promise.all([
      webAppClient.systemFeatures.get(undefined),
      createWebAppLoginProof(),
    ])
    assertCurrentNavigation()
    if (!isCurrentSession()) throw new DOMException('The Web App login changed.', 'AbortError')

    const signin = new URL(`${features.console_web_url.replace(/\/$/, '')}/signin`, location)
    if (!['http:', 'https:'].includes(signin.protocol) || signin.username || signin.password)
      throw new Error('Invalid Account sign-in URL.')

    const redirectUrl = new URL(`${basePath.replace(/\/$/, '')}${returnPath}`, location)
    signin.searchParams.set('is_end_user', '1')
    signin.searchParams.set('redirect_url', returnPath)
    signin.searchParams.set('code_challenge', proof.challenge)
    signin.searchParams.set('code_challenge_method', 'S256')
    if (signingOut) {
      await webAppLogout(null)
      portalLogoutTime.set(Date.now())
      assertCurrentNavigation()
    }
    if (isWebAppPortalSignedOut()) signin.searchParams.set('prompt', 'login')
    storeWebAppLoginTransaction(PORTAL_LOGIN_STORAGE_KEY, proof.verifier, redirectUrl.href)
    window.location.replace(signin.href)
  })()
  pendingLogin = { id, location, signingOut, promise }
  const clearPendingLogin = () => {
    if (pendingLogin?.id === id) pendingLogin = undefined
  }
  void promise.then(clearPendingLogin, clearPendingLogin)
  return promise
}

export function redirectToWebAppPortalSignIn(returnPath: string) {
  return openPortalSignIn(returnPath, false)
}

export function logoutFromWebAppPortal() {
  const { pathname, search } = window.location
  const theme = getMyAppsConsoleTheme(removeWebAppBasePath(pathname), search)
  return openPortalSignIn(theme ? `/my-apps?console_theme=${theme}` : '/my-apps', true)
}

export function completeWebAppPortalLogin() {
  const location = window.location.href
  if (pendingExchange?.location === location) return pendingExchange.promise
  const isCurrentSession = captureWebAppAuthSession()
  const promise = (async () => {
    const callback = new URL(location)
    const loginCode = callback.searchParams.get(WEBAPP_PORTAL_LOGIN_CODE)
    const transaction = readWebAppLoginTransaction(PORTAL_LOGIN_STORAGE_KEY)
    const loggedOutAt = portalLogoutTime.get()
    if (
      !loginCode ||
      !transaction ||
      (loggedOutAt !== null && transaction.createdAt < loggedOutAt) ||
      withWebAppPortalLoginCode(new URL(transaction.redirectUrl), loginCode).href !== location
    )
      throw new Error('Missing or expired Web App portal login transaction.')

    const assertCurrentLogin = () => {
      if (
        !isCurrentSession() ||
        window.location.href !== location ||
        portalLogoutTime.get() !== loggedOutAt
      )
        throw new DOMException('The Web App login changed.', 'AbortError')
    }
    removeWebAppLoginTransaction(PORTAL_LOGIN_STORAGE_KEY)
    await webAppClient.account.session.post({
      body: { login_code: loginCode, code_verifier: transaction.verifier },
    })
    assertCurrentLogin()
    // Check the Cookie before mounting queries that could start another sign-in.
    await webAppClient.account.profile.get(undefined)
    assertCurrentLogin()
    portalLogoutTime.reset()
    startWebAppAccountSession()
    return transaction.redirectUrl
  })()
  pendingExchange = { location, promise }
  return promise
}
