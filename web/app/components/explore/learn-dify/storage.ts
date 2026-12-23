'use client'

import { createLocalStorageState } from 'foxact/create-local-storage-state'

export const LEARN_DIFY_HIDDEN_STORAGE_KEY = 'explore-learn-dify-hidden'

const [_useLearnDifyHidden, useLearnDifyHiddenValue, useSetLearnDifyHidden] =
  createLocalStorageState<boolean>(LEARN_DIFY_HIDDEN_STORAGE_KEY, false)

export const LEARN_DIFY_COUNT_STORAGE_KEY = 'explore-learn-dify-count'

/** How many lessons the last visit had, to keep their place before they load. */
const [, useLearnDifyCountValue, useSetLearnDifyCount] = createLocalStorageState<number>(
  LEARN_DIFY_COUNT_STORAGE_KEY,
  0,
)

/** For the home page's early requests, which start before React renders. */
function isLearnDifyHidden() {
  try {
    // oxlint-disable-next-line no-restricted-globals -- foxact only reads storage through hooks.
    return localStorage.getItem(LEARN_DIFY_HIDDEN_STORAGE_KEY) === 'true'
  } catch {
    return false
  }
}

export {
  isLearnDifyHidden,
  useLearnDifyCountValue,
  useLearnDifyHiddenValue,
  useSetLearnDifyCount,
  useSetLearnDifyHidden,
}
