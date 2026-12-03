import type * as React from 'react'
import { createRootRoute, HeadContent, Outlet, ScriptOnce, Scripts } from '@tanstack/react-router'
import appCss from '../styles/app.css?url'
import { DocsShell } from '../ui/layout'
import { NotFoundPage } from '../ui/not-found'
import { themeScript } from '../ui/theme-toggle'

export const Route = createRootRoute({
  head: () => ({
    meta: [
      { charSet: 'utf-8' },
      { name: 'viewport', content: 'width=device-width, initial-scale=1' },
      { name: 'color-scheme', content: 'light dark' },
      { title: 'Dify UI' },
      {
        name: 'description',
        content:
          "The design system of Dify's frontend: React primitives built on Base UI, design tokens and Tailwind CSS styles.",
      },
    ],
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
  }),
  shellComponent: RootDocument,
  component: RootLayout,
  notFoundComponent: NotFoundPage,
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

function RootLayout() {
  return (
    <DocsShell>
      <Outlet />
    </DocsShell>
  )
}
