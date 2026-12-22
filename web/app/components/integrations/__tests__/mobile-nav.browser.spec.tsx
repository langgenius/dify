import type { ComponentProps } from 'react'
import type { IntegrationSection } from '../routes'
import { createInstance } from 'i18next'
import { createElement, useState } from 'react'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { I18nDirectionProvider } from '@/app/components/provider/i18n-direction'
import common from '@/i18n/locales/en-US/common.json'
import fileScan from '@/i18n/locales/en-US/file-scan.json'
import navigation from '@/i18n/locales/en-US/navigation.json'
import plugin from '@/i18n/locales/en-US/plugin.json'
import workflow from '@/i18n/locales/en-US/workflow.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { installFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import { QueryTestingAdapter } from '@/test/query-state-testing-adapter'
import { IntegrationsNavigation } from '../integrations-nav'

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

const integrationsTitle = navigation['mainNav.integrations']
const toolsGroupTitle = navigation['menus.tools']

function MobileNavigationHarness({
  controlled = false,
  initialSection = 'provider',
}: {
  controlled?: boolean
  initialSection?: IntegrationSection
}) {
  const [section, setSection] = useState<IntegrationSection>(initialSection)

  return (
    <IntegrationsNavigation
      onSectionChange={controlled ? setSection : undefined}
      onSwitchToMarketplace={() => {}}
      section={section}
    />
  )
}

async function setupMobileNav({
  controlled = false,
  initialSection = 'provider',
  locale = 'en-US',
  viewport = { width: 390, height: 844 },
}: {
  controlled?: boolean
  initialSection?: IntegrationSection
  locale?: 'en-US' | 'ar-TN'
  viewport?: { width: number; height: number }
} = {}) {
  await page.viewport(viewport.width, viewport.height)
  const fake = installFakeApi({
    console: {
      workspaces: {
        current: {
          plugin: {
            debuggingKey: {
              get: () => ({
                host: '127.0.0.1',
                port: 5003,
                key: '12345678abcdefghijklmnopqrst87654321',
              }),
            },
            permission: {
              fetch: {
                get: () => ({
                  install_permission: 'everyone',
                  debug_permission: 'everyone',
                }),
              },
            },
            tasks: {
              get: () => ({ tasks: [] }),
            },
          },
        },
      },
    },
  })
  onTestFinished(fake)

  const i18n = createInstance()
  await i18n.init({
    lng: locale,
    fallbackLng: 'en-US',
    keySeparator: false,
    resources: { 'en-US': { common, fileScan, navigation, plugin, workflow } },
  })
  const { wrapper: ConsoleQuery } = createConsoleQueryWrapper({
    workspacePermissionKeys: ['plugin.install', 'plugin.debug', 'plugin.plugin_preferences'],
    features: {
      enable_file_scan: false,
      plugin_debug_enabled: true,
      plugin_github_install_enabled: true,
      plugin_local_package_install_enabled: true,
    },
    systemFeatures: {
      enable_marketplace: true,
      rbac_enabled: false,
    },
  })
  const previousDir = document.documentElement.dir
  const previousLang = document.documentElement.lang
  onTestFinished(() => {
    document.documentElement.dir = previousDir
    document.documentElement.lang = previousLang
  })
  const router = createTestNavigation({ url: '/integrations/model-provider' })
  const screen = await render(
    <ConsoleQuery>
      <I18nextProvider i18n={i18n}>
        <I18nDirectionProvider syncDocument>
          <QueryTestingAdapter>
            <MobileNavigationHarness controlled={controlled} initialSection={initialSection} />
          </QueryTestingAdapter>
        </I18nDirectionProvider>
      </I18nextProvider>
    </ConsoleQuery>,
    { wrapper: router.NavigationProvider },
  )

  return { screen }
}

it('renders a 44px breadcrumb bar with externalized actions and a bottom-docked sheet showing all 10 sections', async () => {
  const { screen } = await setupMobileNav()

  const breadcrumbTrigger = screen.getByRole('button', {
    name: `${integrationsTitle} / ${navigation['settings.provider']}`,
  })
  await expect.element(breadcrumbTrigger).toBeVisible()
  await expect.element(screen.getByRole('button', { name: plugin.installAction })).toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: plugin['debugInfo.title'] }))
    .toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: plugin['privilege.permissions'] }))
    .toBeVisible()

  const barRect = breadcrumbTrigger.element().parentElement!.parentElement!.getBoundingClientRect()
  expect(Math.round(barRect.height)).toBe(44)

  await userEvent.click(breadcrumbTrigger)

  const drawer = screen.getByRole('dialog', { name: integrationsTitle })
  await expect.element(drawer).toBeVisible()
  await expect.element(drawer).toHaveAttribute('data-swipe-direction', 'down')

  const popupRect = drawer.element().getBoundingClientRect()
  expect(Math.round(popupRect.bottom)).toBe(844)

  // Single Integrations title with no visible close button (sr-only close only).
  const titles = drawer.getByRole('heading', { name: integrationsTitle })
  expect(titles.elements()).toHaveLength(1)
  expect(drawer.element().querySelectorAll('h1, h2, h3, h4, h5, h6')).toHaveLength(1)

  const closeButton = drawer.getByRole('button', { name: common['operation.close'] })
  await expect.element(closeButton).toBeInTheDocument()
  await expect.element(closeButton).toHaveAttribute('tabindex', '-1')
  const closeRect = closeButton.element().getBoundingClientRect()
  expect(closeRect.width).toBeLessThanOrEqual(1)
  expect(closeRect.height).toBeLessThanOrEqual(1)

  // Single scroll container: no nested overflow-y-auto/scroll descendant inside DrawerContent.
  const nav = drawer.getByRole('navigation', { name: integrationsTitle })
  await expect.element(nav).toBeVisible()
  const scrollContainer = nav.element().parentElement!
  expect(['auto', 'scroll']).toContain(getComputedStyle(scrollContainer).overflowY)
  const nestedScrollers = [...scrollContainer.querySelectorAll('*')].filter((el) => {
    const overflowY = getComputedStyle(el).overflowY
    return overflowY === 'auto' || overflowY === 'scroll'
  })
  expect(nestedScrollers).toHaveLength(0)

  // All 10 sections are immediately visible, with the 4 Tools entries inside an explicit Tools group.
  const allLinks = nav.getByRole('link').elements()
  expect(allLinks).toHaveLength(10)
  const toolsGroup = drawer.getByRole('group', { name: toolsGroupTitle })
  await expect.element(toolsGroup).toBeVisible()
  expect(
    toolsGroup
      .getByRole('link')
      .elements()
      .map((el) => el.textContent),
  ).toEqual([
    navigation['toolsPage.toolPlugin'],
    'MCP',
    navigation['common.workflowAsTool'],
    navigation['settings.swaggerAPIAsTool'],
  ])
})

it('focuses the active section with a visible focus indicator when opened via keyboard', async () => {
  const { screen } = await setupMobileNav({ initialSection: 'mcp' })

  const breadcrumbTrigger = screen.getByRole('button', {
    name: `${integrationsTitle} / MCP`,
  })
  await expect.element(breadcrumbTrigger).toBeVisible()

  await userEvent.tab()
  await expect.element(breadcrumbTrigger).toHaveFocus()
  await userEvent.keyboard('{Enter}')

  const drawer = screen.getByRole('dialog', { name: integrationsTitle })
  await expect.element(drawer).toBeVisible()

  const activeItem = drawer.getByRole('link', { name: 'MCP' })
  await expect.element(activeItem).toHaveFocus()
  await expect.element(activeItem).toHaveAttribute('aria-current', 'page')
  expect(activeItem.element().matches(':focus-visible')).toBe(true)
})

it('closes the bottom sheet when selecting another section or the active section, and preserves modified link clicks', async () => {
  const { screen } = await setupMobileNav({ controlled: false, initialSection: 'provider' })
  const breadcrumbTrigger = screen.getByRole('button', {
    name: `${integrationsTitle} / ${navigation['settings.provider']}`,
  })

  await userEvent.click(breadcrumbTrigger)
  const drawer = screen.getByRole('dialog', { name: integrationsTitle })
  await expect.element(drawer).toBeVisible()

  // Modified link click keeps the bottom sheet open.
  await userEvent.keyboard('{Control>}')
  await userEvent.click(drawer.getByRole('link', { name: 'MCP' }))
  await userEvent.keyboard('{/Control}')
  await expect.element(drawer).toBeVisible()

  // Plain click on the already-active section closes the sheet.
  await userEvent.click(drawer.getByRole('link', { name: navigation['settings.provider'] }))
  await expect
    .element(screen.getByRole('dialog', { name: integrationsTitle }))
    .not.toBeInTheDocument()

  // Plain click on another section also closes the sheet.
  await userEvent.click(breadcrumbTrigger)
  await expect.element(drawer).toBeVisible()
  await userEvent.click(drawer.getByRole('link', { name: navigation['settings.dataSource'] }))
  await expect
    .element(screen.getByRole('dialog', { name: integrationsTitle }))
    .not.toBeInTheDocument()
})

it('closes the bottom sheet in controlled mode and resets open state across mobile -> desktop -> mobile resizes', async () => {
  const { screen } = await setupMobileNav({ controlled: true, initialSection: 'provider' })

  await userEvent.click(
    screen.getByRole('button', {
      name: `${integrationsTitle} / ${navigation['settings.provider']}`,
    }),
  )
  const drawer = screen.getByRole('dialog', { name: integrationsTitle })
  await expect.element(drawer).toBeVisible()

  await userEvent.click(drawer.getByRole('button', { name: 'MCP' }))
  await expect
    .element(screen.getByRole('dialog', { name: integrationsTitle }))
    .not.toBeInTheDocument()

  const mcpTrigger = screen.getByRole('button', { name: `${integrationsTitle} / MCP` })
  await expect.element(mcpTrigger).toBeVisible()

  await userEvent.click(mcpTrigger)
  await expect.element(drawer).toBeVisible()
  await userEvent.click(drawer.getByRole('button', { name: 'MCP' }))
  await expect
    .element(screen.getByRole('dialog', { name: integrationsTitle }))
    .not.toBeInTheDocument()

  // Open on mobile, resize to desktop (>= 768px) to close, then resize back to mobile and verify it stays closed.
  await userEvent.click(mcpTrigger)
  await expect.element(drawer).toBeVisible()
  await page.viewport(800, 844)
  await expect
    .element(screen.getByRole('dialog', { name: integrationsTitle }))
    .not.toBeInTheDocument()

  await page.viewport(390, 844)
  await expect.element(mcpTrigger).toBeVisible()
  await expect
    .element(screen.getByRole('dialog', { name: integrationsTitle }))
    .not.toBeInTheDocument()
})

it('renders cleanly in RTL with the Tools guide rail on the inline-start (right) side', async () => {
  const { screen } = await setupMobileNav({ locale: 'ar-TN', initialSection: 'mcp' })

  const breadcrumbTrigger = screen.getByRole('button', {
    name: `${integrationsTitle} / MCP`,
  })
  await userEvent.click(breadcrumbTrigger)

  const drawer = screen.getByRole('dialog', { name: integrationsTitle })
  await expect.element(drawer).toBeVisible()

  const toolsGroup = drawer.getByRole('group', { name: toolsGroupTitle })
  await expect.element(toolsGroup).toBeVisible()

  const groupEl = toolsGroup.element()
  const toolsListEl = groupEl.lastElementChild!
  expect(getComputedStyle(toolsListEl).direction).toBe('rtl')

  const groupRect = groupEl.getBoundingClientRect()
  const listRect = toolsListEl.getBoundingClientRect()
  // Logical ms-4 indents from the right edge in RTL, leaving the left edge flush.
  expect(groupRect.right - listRect.right).toBeCloseTo(16, 0)
  expect(Math.abs(listRect.left - groupRect.left)).toBeLessThanOrEqual(1)
  // Logical before:inset-s-0 anchors the vertical guide rail to the right edge in RTL.
  expect(getComputedStyle(toolsListEl, '::before').right).toBe('0px')
})

it('keeps an open GitHub install dialog, entered URL, and input focus intact when resizing across 48rem', async () => {
  const { screen } = await setupMobileNav({ viewport: { width: 1024, height: 844 } })

  await userEvent.click(screen.getByRole('button', { name: plugin.installAction }))
  await userEvent.click(screen.getByRole('menuitem', { name: plugin['source.github'] }))

  const dialog = screen.getByRole('dialog', {
    name: plugin['installFromGitHub.installPlugin'],
  })
  await expect.element(dialog).toBeVisible()

  const repoInput = dialog.getByRole('textbox')
  await expect.element(repoInput).toHaveFocus()
  await userEvent.type(repoInput, 'https://github.com/langgenius/dify-official-plugins')
  await expect.element(repoInput).toHaveValue('https://github.com/langgenius/dify-official-plugins')

  // Simulate desktop browser zoom crossing the 48rem (768px) breakpoint and back.
  await page.viewport(390, 844)
  await expect.element(dialog).toBeVisible()
  await expect.element(repoInput).toHaveValue('https://github.com/langgenius/dify-official-plugins')
  await expect.element(repoInput).toHaveFocus()

  await page.viewport(1024, 844)
  await expect.element(dialog).toBeVisible()
  await expect.element(repoInput).toHaveValue('https://github.com/langgenius/dify-official-plugins')
  await expect.element(repoInput).toHaveFocus()
})

it.each([
  { locale: 'en-US', startEdge: 'left' },
  { locale: 'ar-TN', startEdge: 'right' },
] as const)(
  'indents desktop Tools children from the $startEdge edge in $locale',
  async ({ locale, startEdge }) => {
    const { screen } = await setupMobileNav({
      initialSection: 'mcp',
      locale,
      viewport: { width: 1024, height: 844 },
    })

    const distanceFromStart = (element: Element, container: Element) =>
      Math.abs(
        element.getBoundingClientRect()[startEdge] - container.getBoundingClientRect()[startEdge],
      )
    const toolsTrigger = screen.getByRole('button', { name: toolsGroupTitle, exact: true })
    const toolsLabel = toolsTrigger.getByText(toolsGroupTitle, { exact: true })
    const mcpLink = screen.getByRole('link', { name: 'MCP' })
    const mcpLabel = mcpLink.getByText('MCP')
    await expect.element(mcpLabel).toBeVisible()

    const parentInset = distanceFromStart(toolsLabel.element(), toolsTrigger.element())
    const childInset = distanceFromStart(mcpLabel.element(), mcpLink.element())
    expect(childInset - parentInset).toBeCloseTo(24, 0)
  },
)
