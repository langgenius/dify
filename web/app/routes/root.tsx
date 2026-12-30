import { CSPProvider } from '@langgenius/dify-ui/csp-provider'
import { TooltipProvider } from '@langgenius/dify-ui/tooltip'
import { useQuery } from '@tanstack/react-query'
import { Provider as JotaiProvider } from 'jotai/react'
import { NuqsAdapter } from 'nuqs/adapters/react-router/v8'
import { lazy, Suspense, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import {
  Outlet,
  ScrollRestoration,
  useLocation,
  useMatches,
  useParams,
  useSearchParams,
} from 'react-router'
import { IS_PROD } from '@/config'
import AppAccessBoundary from '@/features/app-access-error/boundary'
import { APP_UNAVAILABLE_PATH } from '@/features/app-access-error/document-constants'
import { SystemFeaturesBootstrapBoundary } from '@/features/system-features/bootstrap-boundary'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { ThemeProvider } from '@/features/theme/provider'
import { getMyAppsConsoleTheme } from '@/features/theme/theme'
import { getRootI18n } from '@/i18n/instance'
import { getRuntimeCspNonce } from '@/utils/csp-nonce'
import { formatDocumentTitle, hasActiveClientDocumentTitle } from '@/utils/document-title'
import { CloudAnalytics } from '../components/base/analytics-consent/cloud-analytics'
import { AgentationLoader } from '../components/devtools/agentation-loader'
import { ReactScanLoader } from '../components/devtools/react-scan/loader'
import { I18nProvider } from '../components/provider/i18n'
import { getHotkeyPlatform } from '../hotkey-platform'
import { HotkeysProvider } from '../hotkeys-provider'
import { AppToaster } from '../notifications/app-toaster'
import { TanStackQueryProvider } from '../query-provider'
import { QueryStateProvider } from '../query-state-provider'
import { startupMarkStorage } from '../startup-mark-storage'
import { RouteAnnouncer } from './announcer'
import { getMatchedRouteTitle } from './handle'
import { RootHydrateFallback } from './helpers'
import { NavigationProgress } from './navigation-progress'
import { resolveRootBranding } from './root-branding'
import { resolveRouteTitle } from './title'
import '../styles/globals.css'
import '../styles/markdown.css'

const UnavailableWebAppRoute = lazy(() =>
  import('./webapp/unavailable.route').then((mod) => ({ default: mod.Component })),
)

function syncFaviconLinks(iconHref: string, includeAppleIcon: boolean) {
  let iconLink = document.querySelector<HTMLLinkElement>('link[rel="icon"]')
  if (!iconLink) {
    iconLink = document.createElement('link')
    iconLink.rel = 'icon'
    document.head.appendChild(iconLink)
  }
  if (iconLink.getAttribute('href') !== iconHref) iconLink.setAttribute('href', iconHref)

  const existingApple = document.querySelector<HTMLLinkElement>('link[rel="apple-touch-icon"]')
  if (includeAppleIcon) {
    const appleLink = existingApple ?? document.createElement('link')
    appleLink.rel = 'apple-touch-icon'
    if (appleLink.getAttribute('href') !== iconHref) appleLink.setAttribute('href', iconHref)
    if (!existingApple) document.head.appendChild(appleLink)
  } else if (existingApple) {
    existingApple.remove()
  }
}

function RouteTitleSync({ applicationTitle }: { applicationTitle: string }) {
  const { i18n } = useTranslation([])
  const language = i18n.language
  const matches = useMatches()
  const params = useParams()
  const [searchParams] = useSearchParams()

  useEffect(() => {
    let cancelled = false

    async function syncTitle() {
      if (!language) return
      const matchedTitle = getMatchedRouteTitle(matches)
      let resolvedTitle: string | null = null
      if (matchedTitle) {
        try {
          resolvedTitle = await resolveRouteTitle(matchedTitle, { params, searchParams })
        } catch {
          resolvedTitle = null
        }
      }

      await Promise.resolve()
      if (cancelled || hasActiveClientDocumentTitle()) return
      document.title = resolvedTitle
        ? formatDocumentTitle(resolvedTitle, applicationTitle)
        : applicationTitle
    }

    void syncTitle()
    return () => {
      cancelled = true
    }
  }, [applicationTitle, language, matches, params, searchParams])

  return null
}

function DocumentBrandingSync() {
  const { data: systemFeatures } = useQuery(systemFeaturesQueryOptions())
  // Until the brand is known, the title and icon stay as `index.html` set them.
  const rootBranding = systemFeatures && resolveRootBranding(systemFeatures)
  const iconHref = rootBranding?.icons.icon
  const includeAppleIcon = Boolean(rootBranding?.icons.apple)

  // The surfaces in `index.html` are for the page that was opened, not for later loading states.
  // They stay until the startup screen has faded out.
  useEffect(() => {
    const fadeOut = document.getElementById('startup-screen')?.getAnimations() ?? []
    void Promise.allSettled(fadeOut.map((animation) => animation.finished)).then(() => {
      delete document.documentElement.dataset.startupShell
    })
  }, [])

  const brandingEnabled = systemFeatures?.branding.enabled
  useEffect(() => {
    if (brandingEnabled !== undefined) startupMarkStorage.set(brandingEnabled ? 'none' : 'dify')
  }, [brandingEnabled])

  useEffect(() => {
    if (iconHref) syncFaviconLinks(iconHref, includeAppleIcon)
  }, [iconHref, includeAppleIcon])

  if (!rootBranding) return null
  return <RouteTitleSync applicationTitle={rootBranding.applicationTitle} />
}

export function RootLayout() {
  const { pathname, search } = useLocation()
  // Match the pre-paint script in index.html. The login handoff preserves the full query.
  const consoleTheme = getMyAppsConsoleTheme(pathname, search)
  const nonce = IS_PROD ? getRuntimeCspNonce() : undefined
  const isServerFlaggedUnavailable = document.documentElement.dataset.appUnavailable === '1'
  const isErrorDocument = pathname === APP_UNAVAILABLE_PATH || isServerFlaggedUnavailable
  const hotkeyPlatform = isErrorDocument ? null : getHotkeyPlatform(navigator.userAgent)
  const content = isServerFlaggedUnavailable ? (
    <Suspense fallback={null}>
      <UnavailableWebAppRoute />
    </Suspense>
  ) : (
    <Outlet />
  )

  return (
    <>
      {!isErrorDocument && <ReactScanLoader />}
      <div className="isolate">
        <JotaiProvider>
          <CSPProvider nonce={nonce}>
            <ThemeProvider nonce={nonce} preferenceOverride={consoleTheme}>
              <NuqsAdapter>
                {isErrorDocument ? (
                  content
                ) : (
                  <QueryStateProvider>
                    <TanStackQueryProvider>
                      <CloudAnalytics />
                      <I18nProvider i18n={getRootI18n()}>
                        <Suspense fallback={<RootHydrateFallback />}>
                          <DocumentBrandingSync />
                          <AppToaster timeout={5000} limit={3} />
                          <SystemFeaturesBootstrapBoundary>
                            <HotkeysProvider platform={hotkeyPlatform}>
                              <TooltipProvider>
                                <AppAccessBoundary>{content}</AppAccessBoundary>
                                {/* After the content, which must have its height to restore a position. */}
                                <ScrollRestoration />
                              </TooltipProvider>
                            </HotkeysProvider>
                          </SystemFeaturesBootstrapBoundary>
                          <NavigationProgress />
                          <RouteAnnouncer />
                        </Suspense>
                      </I18nProvider>
                    </TanStackQueryProvider>
                  </QueryStateProvider>
                )}
              </NuqsAdapter>
            </ThemeProvider>
          </CSPProvider>
        </JotaiProvider>
        {!isErrorDocument && <AgentationLoader />}
      </div>
    </>
  )
}
