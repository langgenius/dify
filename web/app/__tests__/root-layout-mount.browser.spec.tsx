import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it, vi } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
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
