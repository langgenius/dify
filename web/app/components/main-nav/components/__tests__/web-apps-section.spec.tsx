import { renderToReadableStream as renderToReadableStreamWithoutRouter } from 'react-dom/server.node'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import WebAppsSection from '../web-apps-section'

const testNavigation = createTestNavigation({ url: '/published-apps' })
const renderToReadableStream = createRouterTestRenderer(
  renderToReadableStreamWithoutRouter,
  testNavigation,
)

async function renderWebAppsHtml(permissions: string[]) {
  const { wrapper: Wrapper } = createConsoleQueryWrapper({
    workspacePermissionKeys: permissions,
  })
  const onError = vi.fn()
  const stream = await renderToReadableStream(
    <Wrapper>
      <WebAppsSection />
    </Wrapper>,
    { onError },
  )
  const html = await new Response(stream).text()
  return { html, onError }
}

it('server-renders Published apps with app_library.access permission', async () => {
  const { html, onError } = await renderWebAppsHtml(['app_library.access'])
  expect(html).toContain('href="/published-apps"')
  expect(html).toContain('navigation.mainNav.publishedApps')
  expect(html).toContain('aria-current="page"')
  expect(onError).not.toHaveBeenCalled()
})

it('omits Published apps without app_library.access permission', async () => {
  const { html, onError } = await renderWebAppsHtml([])
  expect(html).not.toContain('href="/published-apps"')
  expect(onError).not.toHaveBeenCalled()
})
