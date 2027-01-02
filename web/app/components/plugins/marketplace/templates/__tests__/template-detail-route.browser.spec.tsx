import type { MarketplaceTemplate } from '@dify/contracts/marketplace'
import { useState } from 'react'
import { createBrowserRouter, RouterProvider, useLocation, useParams } from 'react-router'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { ParamBoundary } from '@/app/routes/helpers'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { TemplateDetailRouteProvider } from '../template-detail-route'
import { useOptionalTemplateDetailRoute } from '../template-detail-route-context'
import { parseTemplatesRoute } from '../template-links'

// boundary: the remote iframe is a local document; host message handling and focus stay real.
vi.mock('@/features/marketplace/links', async (importOriginal) => {
  const { localMarketplaceFrameLinks } = await import('@/test/marketplace-frame-links')
  return localMarketplaceFrameLinks(
    await importOriginal<typeof import('@/features/marketplace/links')>(),
  )
})

const id = 'c558a1fb-bb8c-4a5e-9404-d681c6659cf2'

const template: MarketplaceTemplate = {
  id,
  template_name: 'Campaign planner',
  overview: 'Plan a launch campaign.',
  icon: '📄',
  icon_background: '#fff',
  icon_file_key: '',
  publisher_unique_handle: 'dify',
  usage_count: 1200,
  categories: ['marketing'],
}

function OpenButton() {
  const route = useOptionalTemplateDetailRoute()
  return (
    <button type="button" onClick={() => route?.open(template)}>
      Open template
    </button>
  )
}

/** Stands in for the templates page: it reads the category, the filters and a linked template. */
function CatalogPage() {
  const { selection } = parseTemplatesRoute(useParams()['*']?.split('/').filter(Boolean))
  const { search } = useLocation()
  const [draft, setDraft] = useState('')
  return (
    <TemplateDetailRouteProvider initialSelection={selection}>
      <output aria-label="Catalog filters">{search}</output>
      <input
        aria-label="Page state"
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
      />
      <OpenButton />
    </TemplateDetailRouteProvider>
  )
}

let appsLoading = createDeferred<null>()
const currentUrl = () => `${window.location.pathname}${window.location.search}`

beforeEach(() => {
  appsLoading = createDeferred<null>()
  onTestFinished(guardUnexpectedFetch())
  const original = window.location.href
  onTestFinished(() => window.history.replaceState(null, '', original))
})

/** Starts the router on the current history entry, as opening or reloading the page does. */
async function startApp() {
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: 'CLOUD' },
  })
  const router = createBrowserRouter([
    {
      path: '/templates/*',
      element: (
        <ParamBoundary>
          <CatalogPage />
        </ParamBoundary>
      ),
    },
    { path: '/apps', loader: () => appsLoading.promise, element: <h1>Apps</h1> },
  ])
  onTestFinished(() => router.dispose())
  const screen = await render(
    <ConsoleProvider>
      <RouterProvider router={router} />
    </ConsoleProvider>,
  )
  return { router, screen }
}

async function openPage(url: string) {
  window.history.replaceState(null, '', url)
  return startApp()
}

it('opens the real iframe dialog for a template named by the initial URL', async () => {
  const { screen } = await openPage(`/templates/dify/${id}`)
  const dialog = screen.getByRole('dialog', { name: 'dify · plugin.detailPanel.operation.detail' })
  await expect.element(dialog).toBeVisible()
  await expect.element(dialog.getByRole('button', { name: 'common.operation.close' })).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.poll(currentUrl).toBe('/templates')
})

it.each(['/templates', '/templates/marketing', '/templates?q=research&page=2'])(
  'shows the template URL over %s and returns to it',
  async (catalog) => {
    const { screen } = await openPage(catalog)
    await screen.getByRole('textbox', { name: 'Page state' }).fill('kept')
    const open = screen.getByRole('button', { name: 'Open template' })
    await open.click()
    await expect.poll(currentUrl).toBe(`/templates/dify/${id}`)
    const dialog = screen.getByRole('dialog', { name: /Campaign planner/ })
    await expect.element(dialog).toBeVisible()
    await dialog.getByRole('button', { name: 'common.operation.close' }).click()
    await expect.element(dialog).not.toBeInTheDocument()
    await expect.poll(currentUrl).toBe(catalog)
    await expect.element(open).toHaveFocus()
    await expect.element(screen.getByRole('textbox', { name: 'Page state' })).toHaveValue('kept')
  },
)

it('keeps the catalog and its filters through Back, Forward and closing', async () => {
  const { screen } = await openPage('/templates?q=research')
  const pageState = screen.getByRole('textbox', { name: 'Page state' })
  const dialog = screen.getByRole('dialog', { name: /Campaign planner/ })
  await pageState.fill('kept')
  await screen.getByRole('button', { name: 'Open template' }).click()
  await expect.element(dialog).toBeVisible()

  window.history.back()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.poll(currentUrl).toBe('/templates?q=research')

  window.history.forward()
  await expect.element(dialog).toBeVisible()
  await expect.poll(currentUrl).toBe(`/templates/dify/${id}`)

  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.poll(currentUrl).toBe('/templates?q=research')
  await expect.element(screen.getByLabelText('Catalog filters')).toHaveTextContent('?q=research')
  await expect.element(pageState).toHaveValue('kept')
})

it('reopens the template over its catalog after a reload', async () => {
  const { router, screen: opened } = await openPage('/templates?q=research')
  await opened.getByRole('button', { name: 'Open template' }).click()
  await expect.element(opened.getByRole('dialog', { name: /Campaign planner/ })).toBeVisible()
  await opened.unmount()
  router.dispose()

  const { screen } = await startApp()

  await expect.element(screen.getByRole('dialog', { name: /Campaign planner/ })).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.poll(currentUrl).toBe('/templates?q=research')
})

it('drops a filter that the catalog removed without the router', async () => {
  const { screen } = await openPage('/templates?q=research&settings=members')
  window.history.replaceState(window.history.state, '', '/templates?q=research')
  await screen.getByRole('button', { name: 'Open template' }).click()
  await expect.element(screen.getByRole('dialog', { name: /Campaign planner/ })).toBeVisible()

  await userEvent.keyboard('{Escape}')

  await expect.poll(currentUrl).toBe('/templates?q=research')
})

it('leaves the template route after closing a linked template', async () => {
  const { router, screen } = await openPage(`/templates/dify/${id}`)
  await expect.element(screen.getByRole('dialog')).toBeVisible()

  await userEvent.keyboard('{Escape}')

  await expect.poll(currentUrl).toBe('/templates')
  // A search only changes the query, so it stays on the path the router holds.
  expect(router.state.location.pathname).toBe('/templates')
})

it('closes the template at once on install, while the next page is still loading', async () => {
  const { screen } = await openPage('/templates?q=research')
  await screen.getByRole('button', { name: 'Open template' }).click()
  const dialog = screen.getByRole('dialog', { name: /Campaign planner/ })
  await expect.element(dialog).toBeVisible()
  const frame = screen.getByTitle(/Campaign planner/).element() as HTMLIFrameElement

  window.dispatchEvent(
    new MessageEvent('message', {
      data: { type: 'dify-marketplace:install-template', templateId: id },
      origin: 'null',
      source: frame.contentWindow,
    }),
  )

  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(screen.getByRole('heading', { name: 'Apps' })).not.toBeInTheDocument()
  await userEvent.keyboard('{Escape}')
  appsLoading.resolve(null)
  await expect.element(screen.getByRole('heading', { name: 'Apps' })).toBeVisible()
  expect(currentUrl()).toBe(`/apps?template-id=${id}`)
})

it('keeps showing the template until its closing animation has finished', async () => {
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
  onTestFinished(() => {
    vi.unstubAllGlobals()
  })
  await emulateReducedMotion(false)
  const { screen } = await openPage('/templates')
  await screen.getByRole('button', { name: 'Open template' }).click()
  const dialog = screen.getByRole('dialog', { name: /Campaign planner/ })
  await expect.element(dialog).toBeVisible()
  const popup = dialog.element()
  // getAnimations() is also empty before the opening transition starts.
  await expect.element(dialog).not.toHaveAttribute('data-starting-style')
  await expect.poll(() => popup.getAnimations().length).toBe(0)
  const titlesWhileClosing: (string | undefined)[] = []
  popup.addEventListener('transitionstart', (event) => {
    if (event.target === popup && popup.hasAttribute('data-ending-style'))
      titlesWhileClosing.push(popup.querySelector('iframe')?.title)
  })

  await userEvent.keyboard('{Escape}')

  await expect.poll(() => titlesWhileClosing[0]).toMatch(/Campaign planner/)
  await expect.element(dialog).not.toBeInTheDocument()
})
