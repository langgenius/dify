import type { MarketplaceTemplate } from '@dify/contracts/marketplace'
import type { TestNavigation } from '@/test/next-navigation'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { ThemeProvider } from '@/features/theme/provider'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { createBrowserRouterWrapper } from '@/test/browser-router'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createTestNavigation } from '@/test/next-navigation'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import TemplateCard from '../template-card'
import { TemplateDetailRouteProvider } from '../template-detail-route'

// boundary: the external iframe document stays local; URL builders and the host dialog remain real.
vi.mock('@/features/marketplace/links', async (importOriginal) => {
  const { localMarketplaceFrameLinks } = await import('@/test/marketplace-frame-links')
  return localMarketplaceFrameLinks(
    await importOriginal<typeof import('@/features/marketplace/links')>(),
  )
})

const template: MarketplaceTemplate = {
  id: 'template/one',
  template_name: 'Campaign planner',
  overview: 'Plan a launch campaign.',
  icon: '📄',
  icon_background: '#fff',
  icon_file_key: '',
  publisher_unique_handle: 'dify',
  usage_count: 1200,
  categories: ['marketing'],
  badges: ['partner'],
}

let navigation: TestNavigation

beforeEach(() => {
  onTestFinished(guardUnexpectedFetch())
  const before = window.location.href
  onTestFinished(() => window.history.replaceState(null, '', before))
})

async function renderCard(
  edition: 'CLOUD' | 'COMMUNITY' | 'ENTERPRISE' = 'CLOUD',
  routed = false,
  data = template,
) {
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: edition },
  })
  const url = window.location.pathname + window.location.search
  navigation = createTestNavigation({ url })
  // An opened template shows its own URL, which only the real router writes.
  const NavigationProvider = routed
    ? createBrowserRouterWrapper(url).wrapper
    : navigation.NavigationProvider
  const card = <TemplateCard partnerText="Verified by a Dify partner" template={data} />
  return render(
    <NavigationProvider>
      <ConsoleProvider>
        <ThemeProvider defaultPreference="dark">
          <div style={{ width: 320 }}>
            {routed ? <TemplateDetailRouteProvider>{card}</TemplateDetailRouteProvider> : card}
          </div>
        </ThemeProvider>
      </ConsoleProvider>
    </NavigationProvider>,
  )
}

it('counts all hidden dependencies when a template card narrows', async () => {
  const deps = Array.from({ length: 10 }, (_, i) => `demo/provider-${i}`)
  const screen = await renderCard('CLOUD', false, { ...template, deps_plugins: deps })
  const article = screen.getByRole('article').element()
  await expect.element(screen.getByText('+3', { exact: true })).toBeVisible()
  article.style.width = '192px'
  await expect
    .poll(() => {
      const count = article.querySelectorAll('[role="img"][aria-label^="demo/"]').length
      const counter = [...article.querySelectorAll('span')].find(
        (node) => node.textContent === `+${10 - count}` && !node.hasAttribute('aria-hidden'),
      )
      return (
        count < 7 &&
        !!counter &&
        counter.getBoundingClientRect().right <= article.getBoundingClientRect().right
      )
    })
    .toBe(true)
  const row = article.querySelector('[aria-label="demo/provider-0"]')!.parentElement!
  row.style.width = '214px'
  await expect.element(screen.getByText('+3', { exact: true })).toBeVisible()
})

it('opens the real detail dialog before allowing its matching iframe message to import the template', async () => {
  const screen = await renderCard()
  const card = screen.getByRole('button', { name: 'Campaign planner' })
  await card.click()
  const dialog = screen.getByRole('dialog', { name: /Campaign planner/ })
  await expect.element(dialog).toBeVisible()
  expect(navigation.router.push).not.toHaveBeenCalled()
  const frame = screen.getByTitle('Campaign planner · plugin.detailPanel.operation.detail')
  await expect.element(frame).toBeVisible()
  const frameElement = frame.element() as HTMLIFrameElement
  expect(Object.fromEntries(new URL(frameElement.src).searchParams)).toEqual({
    language: 'en-US',
    source: window.location.origin,
    theme: 'dark',
    view: 'modal',
  })
  window.dispatchEvent(
    new MessageEvent('message', {
      data: { type: 'dify-marketplace:install-template', templateId: 'another-template' },
      origin: 'null',
      source: frameElement.contentWindow,
    }),
  )
  expect(navigation.router.push).not.toHaveBeenCalled()
  await expect.element(dialog).toBeVisible()
  window.dispatchEvent(
    new MessageEvent('message', {
      data: { type: 'dify-marketplace:install-template', templateId: template.id },
      origin: 'null',
      source: frameElement.contentWindow,
    }),
  )
  expect(navigation.router.push).toHaveBeenCalledExactlyOnceWith('/apps?template-id=template%2Fone')
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(card).toHaveFocus()
})

it('installs once when a second request arrives during the closing animation', async () => {
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
  onTestFinished(() => {
    vi.unstubAllGlobals()
  })
  await emulateReducedMotion(false)
  const screen = await renderCard()
  await screen.getByRole('button', { name: 'Campaign planner' }).click()
  const dialog = screen.getByRole('dialog', { name: /Campaign planner/ })
  await expect.element(dialog).toBeVisible()
  const popup = dialog.element()
  await expect.poll(() => popup.getAnimations().length).toBe(0)
  const requestInstall = () =>
    window.dispatchEvent(
      new MessageEvent('message', {
        data: { type: 'dify-marketplace:install-template', templateId: template.id },
        origin: 'null',
        source: popup.querySelector('iframe')!.contentWindow,
      }),
    )
  popup.addEventListener('transitionstart', (event) => {
    if (event.target === popup && popup.hasAttribute('data-ending-style')) requestInstall()
  })
  const closing = new Promise((resolve) =>
    popup.addEventListener('transitionstart', resolve, { once: true }),
  )

  requestInstall()

  await closing
  await expect.element(dialog).not.toBeInTheDocument()
  expect(navigation.router.push).toHaveBeenCalledOnce()
})

it('opens a routed template from the catalog using its real dialog', async () => {
  window.history.replaceState(null, '', '/templates')
  const screen = await renderCard('CLOUD', true)
  const card = screen.getByRole('button', { name: 'Campaign planner' })
  await card.click()
  await expect.poll(() => window.location.pathname).toBe('/templates/dify/template%2Fone')
  await expect.element(screen.getByRole('dialog', { name: /Campaign planner/ })).toBeVisible()
})

it.each(['icon', 'partner badge', 'dependencies'] as const)(
  'opens the template when the user clicks its %s',
  async (part) => {
    const screen = await renderCard('CLOUD', false, { ...template, deps_plugins: ['demo/one'] })
    const article = screen.getByRole('article')
    const card = article.element().getBoundingClientRect()
    const badge = screen
      .getByText('Verified by a Dify partner')
      .element()
      .parentElement!.getBoundingClientRect()
    const position = {
      icon: { x: 36, y: 36 },
      'partner badge': { x: badge.x - card.x + 8, y: badge.y - card.y + 8 },
      dependencies: { x: 28, y: card.height - 28 },
    }[part]

    await article.click({ position })

    await expect.element(screen.getByRole('dialog', { name: /Campaign planner/ })).toBeVisible()
  },
)

it.each(['COMMUNITY', 'ENTERPRISE'] as const)(
  'keeps %s template links external and leaves the catalog URL unchanged',
  async (edition) => {
    window.history.replaceState(null, '', '/templates?q=research')
    const before = window.location.href
    const screen = await renderCard(edition, true)
    const link = screen.getByRole('link', { name: template.template_name })
    await expect.element(link).toBeVisible()
    const url = new URL(link.element().getAttribute('href')!)
    expect(url.origin).toBe('https://marketplace.dify.ai')
    expect(url.pathname).toBe('/template/dify/template%2Fone')
    expect(Object.fromEntries(url.searchParams)).toEqual({
      source: window.location.origin,
      language: 'en-US',
      theme: 'dark',
    })
    await expect.element(link).toHaveAttribute('target', '_blank')
    await expect.element(link).toHaveAttribute('rel', 'noopener noreferrer')
    // Native keyboard focus proves the real link remains operable without opening a remote document.
    await userEvent.tab()
    await expect.element(link).toHaveFocus()
    await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
    expect(window.location.href).toBe(before)
  },
)
