import type { ReactNode } from 'react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it, vi } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
import Link from '@/next/link'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { setupFakeApi } from '@/test/fake-api'
import RootLayout from '../layout'

setupFakeApi({
  console: {
    systemFeatures: {
      get: () => createSystemFeaturesFixture(),
    },
  },
})

describe('RootLayout real browser mount with Suspense i18n', () => {
  it('mounts I18nClientProvider and AppToaster without suspending infinitely', async () => {
    const originalError = console.error
    const errorSpy = vi.spyOn(console, 'error').mockImplementation((...args: unknown[]) => {
      if (
        typeof args[0] === 'string' &&
        args[0].includes('Encountered a script tag while rendering React component')
      ) {
        return
      }
      originalError(...args)
    })

    try {
      const router = createMemoryRouter(
        [
          {
            element: <RootLayout />,
            children: [{ path: '/signin', element: <main>Console Sign-in Ready</main> }],
          },
        ],
        { initialEntries: ['/signin'] },
      )
      const screen = await render(<RouterProvider router={router} />)

      await expect.element(screen.getByRole('main')).toHaveTextContent('Console Sign-in Ready')
      await expect
        .element(screen.getByRole('region', { name: /notifications/i }))
        .toBeInTheDocument()
    } finally {
      errorSpy.mockRestore()
    }
  })
})

describe('RootLayout scroll position', () => {
  const renderTallPages = async () => {
    const tallPage = (name: string, links: ReactNode) => (
      <main aria-label={name} style={{ height: 3000 }}>
        <div style={{ paddingTop: 1500 }}>{links}</div>
      </main>
    )
    const router = createMemoryRouter(
      [
        {
          element: <RootLayout />,
          children: [
            {
              path: '/first',
              element: tallPage(
                'first',
                <>
                  <Link href="/second">Next page</Link>
                  <Link href="/first?tab=2" scroll={false}>
                    Next tab
                  </Link>
                </>,
              ),
            },
            { path: '/second', element: tallPage('second', null) },
          ],
        },
      ],
      { initialEntries: ['/first'] },
    )
    const screen = await render(<RouterProvider router={router} />)
    await expect.element(screen.getByRole('main', { name: 'first' })).toBeInTheDocument()
    window.scrollTo(0, 1200)
    return { router, screen }
  }

  it('starts the next page at the top and returns to the previous position on Back', async () => {
    const { router, screen } = await renderTallPages()

    await screen.getByRole('link', { name: 'Next page' }).click()
    await expect.element(screen.getByRole('main', { name: 'second' })).toBeInTheDocument()
    await expect.poll(() => window.scrollY).toBe(0)

    await router.navigate(-1)
    await expect.element(screen.getByRole('main', { name: 'first' })).toBeInTheDocument()
    await expect.poll(() => window.scrollY).toBe(1200)
  })

  it('stays in place for a link that opts out of scrolling', async () => {
    const { router, screen } = await renderTallPages()

    await screen.getByRole('link', { name: 'Next tab' }).click()

    await expect.poll(() => router.state.location.search).toBe('?tab=2')
    expect(window.scrollY).toBe(1200)
  })
})
