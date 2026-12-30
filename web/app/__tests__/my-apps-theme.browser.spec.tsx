import { createMemoryRouter, RouterProvider } from 'react-router'
import { cdp } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { hold, route, setupFakeApi } from '@/test/fake-api'
import { allowNextThemesScriptWarning } from '@/test/next-themes'
import MyApps from '../(end-user)/my-apps/page'
import RootLayout from '../layout'

const fake = setupFakeApi({
  console: { systemFeatures: { get: () => createSystemFeaturesFixture() } },
  routes: [
    route('GET', 'public', '/me/apps', () => ({
      data: [
        {
          id: '11111111-1111-4111-8111-111111111111',
          app_code: 'assistant',
          name: 'Assistant',
          mode: 'advanced-chat',
          icon_type: 'emoji',
          icon: '🤖',
          icon_background: '#D5F5F6',
          description: '',
          is_favorite: false,
          last_used_at: 100,
        },
      ],
      has_more: false,
      next_cursor: null,
    })),
  ],
})

const root = document.documentElement

async function openMyApps(url: string) {
  allowNextThemesScriptWarning()
  onTestFinished(() => {
    localStorage.removeItem('theme')
    root.dataset.theme = 'light'
    root.style.colorScheme = ''
  })
  const router = createMemoryRouter(
    [
      {
        element: <RootLayout />,
        children: [
          { path: '/my-apps', element: <MyApps /> },
          { path: '/chat/:token', element: <main>Chat</main> },
        ],
      },
    ],
    { initialEntries: [url] },
  )
  const screen = await render(<RouterProvider router={router} />)
  return { router, screen }
}

// spec: webapp-auth-and-passport/my-apps-follows-the-console-appearance-from-visited-apps
it('keeps the console theme through loading and the list, leaving the standalone app preference intact', async () => {
  const apps = hold(fake.route('GET', 'public', '/me/apps'))
  localStorage.setItem('theme', 'dark')
  const { router, screen } = await openMyApps('/my-apps?console_theme=light')
  await apps.arrived
  await expect.element(screen.getByRole('status', { name: 'common.loading' })).toBeVisible()
  expect(root.dataset.theme).toBe('light')
  apps.release()
  await expect
    .element(screen.getByRole('link', { name: 'Assistant' }))
    .toHaveAttribute('href', '/chat/assistant')
  expect(root.dataset.theme).toBe('light')
  expect(router.state.location.search).toBe('?console_theme=light')
  expect(localStorage.getItem('theme')).toBe('dark')

  await router.navigate('/chat/assistant?console_theme=light')
  await expect.poll(() => root.dataset.theme).toBe('dark')
  await router.navigate('/my-apps')
  await expect.element(screen.getByRole('link', { name: 'Assistant' })).toBeVisible()
  expect(root.dataset.theme).toBe('dark')
})

// spec: webapp-auth-and-passport/my-apps-follows-the-console-appearance-from-visited-apps
it('uses a dark console on a light system and tracks changes only when the console follows the system', async () => {
  async function setScheme(value: string) {
    await cdp().send('Emulation.setEmulatedMedia', {
      features: [{ name: 'prefers-color-scheme', value }],
    })
  }
  onTestFinished(() => setScheme(''))
  await setScheme('light')
  localStorage.setItem('theme', 'system')
  const { router, screen } = await openMyApps('/my-apps?console_theme=dark')
  await expect.element(screen.getByRole('link', { name: 'Assistant' })).toBeVisible()
  expect(root.dataset.theme).toBe('dark')

  await router.navigate('/my-apps?console_theme=system')
  await expect.poll(() => root.dataset.theme).toBe('light')
  await setScheme('dark')
  await expect.poll(() => root.dataset.theme).toBe('dark')
  expect(localStorage.getItem('theme')).toBe('system')
})
