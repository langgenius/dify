import { v4 as uuid } from 'uuid'
import { API_PREFIX } from '@/config'
import { fetchWithRetry } from '@/utils'
import { isClient } from '@/utils/client'
import { httpErrorFromResponse, isHttpErrorStatus } from './http-error'

const LOCAL_STORAGE_KEY = 'is_other_tab_refreshing'
const TAB_ID_KEY = 'token_refresh_tab_id'

let isRefreshing = false

/** Names this tab in the refresh lock. Session storage outlives the document but not the tab. */
function getTabId() {
  const existing = sessionStorage.getItem(TAB_ID_KEY)
  if (existing) return existing
  const tabId = uuid()
  sessionStorage.setItem(TAB_ID_KEY, tabId)
  return tabId
}

/**
 * A page can be replaced after it takes the lock and before it releases it. This document holds no
 * lock while it is not refreshing, so one with this tab's name was left by the previous document.
 */
function releaseLockLeftByPreviousDocument() {
  // oxlint-disable-next-line no-restricted-properties -- Imperative auth refresh mutex reads the cross-tab refresh lock synchronously outside React hooks.
  if (!isRefreshing && globalThis.localStorage.getItem(LOCAL_STORAGE_KEY) === getTabId())
    releaseRefreshLock()
}

function waitUntilTokenRefreshed() {
  return new Promise<void>((resolve) => {
    function _check() {
      // oxlint-disable-next-line no-restricted-properties -- Imperative auth refresh mutex coordinates cross-tab refresh locks synchronously outside React hooks.
      const isRefreshingSign = globalThis.localStorage.getItem(LOCAL_STORAGE_KEY)
      if (isRefreshingSign || isRefreshing) {
        setTimeout(() => {
          _check()
        }, 1000)
      } else {
        resolve()
      }
    }
    _check()
  })
}

const isRefreshingSignAvailable = function (delta: number) {
  const nowTime = new Date().getTime()
  // oxlint-disable-next-line no-restricted-properties -- Imperative auth refresh mutex reads the cross-tab refresh timestamp synchronously outside React hooks.
  const lastTime = globalThis.localStorage.getItem('last_refresh_time') || '0'
  return nowTime - Number.parseInt(lastTime) <= delta
}

// only one request can send
async function getNewAccessToken(timeout: number): Promise<void> {
  try {
    releaseLockLeftByPreviousDocument()
    // oxlint-disable-next-line no-restricted-properties -- Imperative auth refresh mutex reads the cross-tab refresh lock synchronously outside React hooks.
    const isRefreshingSign = globalThis.localStorage.getItem(LOCAL_STORAGE_KEY)
    if ((isRefreshingSign && isRefreshingSignAvailable(timeout)) || isRefreshing) {
      await waitUntilTokenRefreshed()
    } else {
      isRefreshing = true
      // oxlint-disable-next-line no-restricted-properties -- Imperative auth refresh mutex sets the cross-tab refresh lock synchronously outside React hooks.
      globalThis.localStorage.setItem(LOCAL_STORAGE_KEY, getTabId())
      // oxlint-disable-next-line no-restricted-properties -- Imperative auth refresh mutex records the cross-tab refresh timestamp synchronously outside React hooks.
      globalThis.localStorage.setItem('last_refresh_time', new Date().getTime().toString())
      globalThis.addEventListener('beforeunload', releaseRefreshLock)

      // Do not use baseFetch to refresh tokens.
      // If a 401 response occurs and baseFetch itself attempts to refresh the token,
      // it can lead to an infinite loop if the refresh attempt also returns 401.
      // To avoid this, handle token refresh separately in a dedicated function
      // that does not call baseFetch and uses a single retry mechanism.
      const [error, ret] = await fetchWithRetry(
        // oxlint-disable-next-line no-restricted-properties -- Token refresh must bypass baseFetch/consoleClient to prevent infinite 401 refresh recursion.
        globalThis.fetch(`${API_PREFIX}/refresh-token`, {
          method: 'POST',
          credentials: 'include', // Important: include cookies in the request
          headers: {
            'Content-Type': 'application/json;utf-8',
          },
          // No body needed - refresh token is in cookie
        }),
      )
      if (error) {
        return Promise.reject(error)
      } else {
        if (isHttpErrorStatus(ret.status)) throw await httpErrorFromResponse(ret)
      }
    }
  } catch (error) {
    console.error(error)
    return Promise.reject(error instanceof Error ? error : new Error(String(error)))
  } finally {
    releaseRefreshLock()
  }
}

function releaseRefreshLock() {
  // Always clear the refresh lock to avoid cross-tab deadlocks.
  // This is safe to call multiple times and from tabs that were only waiting.
  isRefreshing = false
  // oxlint-disable-next-line no-restricted-properties -- Unload/finally cleanup clears the cross-tab refresh lock synchronously outside React hooks.
  globalThis.localStorage.removeItem(LOCAL_STORAGE_KEY)
  // oxlint-disable-next-line no-restricted-properties -- Unload/finally cleanup clears the cross-tab refresh timestamp synchronously outside React hooks.
  globalThis.localStorage.removeItem('last_refresh_time')
  globalThis.removeEventListener('beforeunload', releaseRefreshLock)
}

export async function refreshAccessTokenOrReLogin(timeout: number) {
  if (!isClient) return Promise.reject(new Error('refresh token is client-only'))

  return Promise.race([
    new Promise<void>((resolve, reject) =>
      setTimeout(() => {
        releaseRefreshLock()
        reject(new Error('request timeout'))
      }, timeout),
    ),
    getNewAccessToken(timeout),
  ])
}
