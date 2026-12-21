import type { ComponentProps } from 'react'
import { createInstance } from 'i18next'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { createElement } from 'react'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { I18nDirectionProvider } from '@/app/components/provider/i18n-direction'
import { ThemeProvider } from '@/features/theme/provider'
import accountSettings from '@/i18n/locales/en-US/account-settings.json'
import app from '@/i18n/locales/en-US/app.json'
import common from '@/i18n/locales/en-US/common.json'
import contacts from '@/i18n/locales/en-US/contacts.json'
import navigation from '@/i18n/locales/en-US/navigation.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createTestNavigation } from '@/test/next-navigation'
import { MainNavMobileBar } from '../mobile-nav'

vi.unmock('react-i18next')

// boundary: Next Link needs an app-router runtime; the anchor preserves native click semantics here.
vi.mock('@/next/link', () => ({
  default: ({
    onClick,
    prefetch: _prefetch,
    scroll: _scroll,
    ...props
  }: ComponentProps<'a'> & { prefetch?: boolean | null; scroll?: boolean }) =>
    createElement('a', {
      ...props,
      onClick: (event) => {
        onClick?.(event)
        if (!event.defaultPrevented) event.preventDefault()
      },
    }),
}))

const menuName = common['navigation.primary']

async function openMenu(locale: 'en-US' | 'ar-TN' = 'en-US') {
  await page.viewport(390, 720)
  const i18n = createInstance()
  await i18n.init({
    lng: locale,
    fallbackLng: 'en-US',
    keySeparator: false,
    resources: { 'en-US': { accountSettings, app, common, contacts, navigation } },
  })
  const { wrapper: ConsoleQuery } = createConsoleQueryWrapper({
    currentWorkspace: { role: 'owner' },
    features: { enable_skill: false },
    systemFeatures: { enable_marketplace: false },
  })
  const router = createTestNavigation({ url: '/apps' })
  const screen = await render(
    <ConsoleQuery>
      <I18nextProvider i18n={i18n}>
        <I18nDirectionProvider syncDocument={false}>
          <NuqsTestingAdapter>
            <ThemeProvider defaultPreference="light">
              <MainNavMobileBar />
            </ThemeProvider>
          </NuqsTestingAdapter>
        </I18nDirectionProvider>
      </I18nextProvider>
    </ConsoleQuery>,
    { wrapper: router.NavigationProvider },
  )
  const trigger = screen.getByRole('button', { name: menuName })
  await userEvent.click(trigger)
  const drawer = screen.getByRole('dialog', { name: menuName })
  await expect.element(drawer).toBeVisible()
  return { drawer, router, screen, trigger }
}

it('closes after following a client-side link', async () => {
  const { drawer, screen, trigger } = await openMenu()

  await userEvent.click(drawer.getByRole('link', { name: 'Knowledge' }))

  await expect.element(screen.getByRole('dialog', { name: menuName })).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
})

it('omits Visited apps from the open drawer when Web App Account sign-in is disabled', async () => {
  const { drawer } = await openMenu()

  await expect
    .element(drawer.getByRole('navigation', { name: navigation['mainNav.visitedApps'] }))
    .not.toBeInTheDocument()
})

it('keeps modified and non-navigation actions open until the real close control is used', async () => {
  const { drawer, screen, trigger } = await openMenu()

  await userEvent.keyboard('{Control>}')
  await userEvent.click(drawer.getByRole('link', { name: 'Knowledge' }))
  await userEvent.keyboard('{/Control}')
  await userEvent.click(drawer.getByTitle('Workspace'))
  await expect.element(screen.getByRole('dialog', { name: menuName })).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(screen.getByRole('dialog', { name: menuName })).toBeVisible()

  await userEvent.click(drawer.getByRole('button', { name: 'Close' }))

  await expect.element(screen.getByRole('dialog', { name: menuName })).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()
})

it('closes for public route changes and real desktop viewport transitions', async () => {
  const { router, screen, trigger } = await openMenu()
  router.navigate('/datasets')
  await expect.element(screen.getByRole('dialog', { name: menuName })).not.toBeInTheDocument()

  await userEvent.click(trigger)
  await expect.element(screen.getByRole('dialog', { name: menuName })).toBeVisible()
  await page.viewport(1024, 720)

  await expect.element(screen.getByRole('dialog', { name: menuName })).not.toBeInTheDocument()
})

it.each([
  { locale: 'en-US', swipeDirection: 'left', expectedLeft: 0, expectedRight: 240 },
  { locale: 'ar-TN', swipeDirection: 'right', expectedLeft: 150, expectedRight: 390 },
] as const)(
  'names the drawer via DrawerTitle and aligns swipe direction for $locale',
  async ({ locale, swipeDirection, expectedLeft, expectedRight }) => {
    const { drawer } = await openMenu(locale)

    const title = drawer.getByRole('heading', { name: menuName })
    await expect.element(title).toBeInTheDocument()
    await expect.element(drawer).toHaveAttribute('aria-labelledby', title.element().id)
    await expect.element(drawer).not.toHaveAttribute('aria-label')
    await expect.element(drawer).toHaveAttribute('data-swipe-direction', swipeDirection)

    const rect = drawer.element().getBoundingClientRect()
    expect(rect.width).toBe(240)
    expect(rect.left).toBe(expectedLeft)
    expect(rect.right).toBe(expectedRight)
  },
)
