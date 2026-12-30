import type { DetailSidebarMode } from './cookie'
import { atom } from 'jotai'
import { atomWithLazy } from 'jotai/utils'
import Cookies from 'js-cookie'
import { DETAIL_SIDEBAR_COOKIE_NAME, parseDetailSidebarMode } from './cookie'

export const detailSidebarModeAtom = atomWithLazy(() =>
  parseDetailSidebarMode(Cookies.get(DETAIL_SIDEBAR_COOKIE_NAME)),
)

/** The page that needs the sidebar's space. The sidebar collapses there; the preference stays. */
export const detailSidebarCollapsedOnAtom = atom<string | null>(null)

export const setDetailSidebarModeAtom = atom(null, (_get, set, mode: DetailSidebarMode) => {
  set(detailSidebarModeAtom, mode)
  set(detailSidebarCollapsedOnAtom, null)
  Cookies.set(DETAIL_SIDEBAR_COOKIE_NAME, mode, {
    expires: 365,
    path: '/',
    sameSite: 'lax',
  })
})
