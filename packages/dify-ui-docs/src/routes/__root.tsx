import { createRootRoute, HeadContent, Outlet, ScriptOnce, Scripts } from '@tanstack/react-router'
import * as React from 'react'
import { rootHeadMeta } from '../site/seo'
import appCss from '../styles/app.css?url'
import { DocsShell } from '../ui/layout'
import { NotFoundPage } from '../ui/not-found'
import { themeScript } from '../ui/theme-toggle'

export const Route = createRootRoute({
  head: ({ match, matches }) => {
    const isNotFound =
      match._notFound === true ||
      match.status === 'notFound' ||
      matches.some(
        (item) => item.pathname === '/404' || item._notFound === true || item.status === 'notFound',
      )
    return {
      meta: rootHeadMeta(isNotFound),
      links: [
        {
          rel: 'preload',
          href: '/fonts/paper-mono.woff2',
          as: 'font',
          type: 'font/woff2',
          crossOrigin: 'anonymous',
        },
        { rel: 'stylesheet', href: '/fonts/paper-mono.css' },
        { rel: 'stylesheet', href: appCss },
        { rel: 'icon', href: '/favicon.ico', sizes: '64x64' },
        { rel: 'icon', href: '/favicon.svg', type: 'image/svg+xml' },
      ],
    }
  },
  shellComponent: RootDocument,
  component: RootLayout,
  notFoundComponent: RootNotFound,
})

function RootDocument({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" data-theme="light" suppressHydrationWarning>
      <head>
        <ScriptOnce>{themeScript}</ScriptOnce>
        <HeadContent />
      </head>
      <body>
        <div id="app">{children}</div>
        <Scripts />
      </body>
    </html>
  )
}

function RootNotFound() {
  return (
    <React.Suspense>
      <NotFoundPage />
    </React.Suspense>
  )
}

function RootLayout() {
  return (
    <DocsShell>
      <Outlet />
    </DocsShell>
  )
}
