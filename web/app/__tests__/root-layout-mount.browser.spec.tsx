import { describe, expect, it, vi } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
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
      const { NavigationProvider } = createTestNavigation({ url: '/signin' })

      const screen = await render(
        <NavigationProvider>
          <RootLayout>
            <main>Console Sign-in Ready</main>
          </RootLayout>
        </NavigationProvider>,
      )

      await expect.element(screen.getByRole('main')).toHaveTextContent('Console Sign-in Ready')
      await expect
        .element(screen.getByRole('region', { name: /notifications/i }))
        .toBeInTheDocument()
    } finally {
      errorSpy.mockRestore()
    }
  })
})
