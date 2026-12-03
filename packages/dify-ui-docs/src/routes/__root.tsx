import type * as React from 'react'
import { createRootRoute, HeadContent, Outlet, ScriptOnce, Scripts } from '@tanstack/react-router'
import appCss from '../styles/app.css?url'
import { DocsShell } from '../ui/layout'
import { themeScript } from '../ui/theme-toggle'

export const Route = createRootRoute({
  head: () => ({
    meta: [
      { charSet: 'utf-8' },
      { name: 'viewport', content: 'width=device-width, initial-scale=1' },
      { title: 'Dify UI' },
    ],
    links: [{ rel: 'stylesheet', href: appCss }],
  }),
  shellComponent: RootDocument,
  component: RootLayout,
  notFoundComponent: NotFound,
})

function RootDocument({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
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

function NotFound() {
  return (
    <div className="docs-prose">
      <h1>Page not found</h1>
      <p>This page does not exist in the Dify UI documentation.</p>
    </div>
  )
}
