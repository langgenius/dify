import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, pendingResponse, setupFakeApi } from '@/test/fake-api'
import { createInstalledPluginFixture } from '@/test/fixtures/plugin'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import PluginCategoryPage from '../plugin-category-page'

const createPlugin = (name: string) => {
  const plugin = createInstalledPluginFixture({
    id: name,
    installation_id: name,
    plugin_id: `langgenius/${name}`,
    plugin_unique_identifier: `langgenius/${name}:1.0.0@test`,
  })
  return {
    ...plugin,
    declaration: {
      ...plugin.declaration,
      name,
      icon: 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==',
      label: { en_US: name },
    },
  }
}

const listOf = (plugins: ReturnType<typeof createPlugin>[], hasMore = false) => ({
  plugins,
  builtin_tools: [],
  has_more: hasMore,
})

const fake = setupFakeApi({
  console: {
    workspaces: {
      current: {
        plugin: {
          byCategory: { list: { get: () => listOf([]) } },
          install: { pkg: { post: () => pendingResponse() } },
          list: {
            installations: { ids: { post: () => ({ plugins: [] }) } },
            latestVersions: { post: () => ({ versions: {} }) },
          },
          tasks: { get: () => ({ tasks: [] }) },
          upload: { pkg: { post: () => pendingResponse() } },
        },
      },
    },
  },
})
const list = () => fake.console.workspaces.current.plugin.byCategory.list.get

async function renderPage() {
  const { wrapper } = createConsoleQueryWrapper({
    features: { plugin_github_install_enabled: true, plugin_local_package_install_enabled: true },
    systemFeatures: { enable_marketplace: false },
    workspacePermissionKeys: ['plugin.install', 'plugin.delete'],
  })
  const { wrapper: UrlProvider } = createNuqsTestWrapper()
  await render(
    <UrlProvider>
      <div className="flex h-150 flex-col">
        <PluginCategoryPage
          category={PluginCategoryEnum.tool}
          layout={({ body, toolbar }) => (
            <>
              {toolbar}
              {body}
            </>
          )}
        />
      </div>
    </UrlProvider>,
    { wrapper },
  )
}

const nextFrame = () => new Promise((resolve) => requestAnimationFrame(resolve))
const retry = page.getByRole('button', { name: 'common.operation.retry' })

it('stops loading pages after one fails until the user retries', async () => {
  let isNextPageAvailable = false
  list().mockImplementation(({ query }) => {
    if (query?.page !== 2) return listOf([createPlugin('first')], true)
    if (!isNextPageAvailable) throw apiError({ status: 500, message: 'Unavailable' })
    return listOf([createPlugin('second')])
  })
  await renderPage()

  await expect.element(page.getByRole('alert')).toHaveTextContent('common.errorBoundary.title')
  for (let frame = 0; frame < 10; frame++) await nextFrame()
  expect(list()).toHaveBeenCalledTimes(2)
  await expect.element(page.getByRole('button', { name: 'first', exact: true })).toBeVisible()

  isNextPageAvailable = true
  await retry.click()
  await expect.element(page.getByRole('button', { name: 'second', exact: true })).toBeVisible()
  await expect.element(page.getByRole('alert')).not.toBeInTheDocument()
  expect(list()).toHaveBeenCalledTimes(3)
})

it('reports a failed load instead of an empty category', async () => {
  const request = hold(list())
  await renderPage()
  await request.arrived
  request.reject(apiError({ status: 500, message: 'Unavailable' }))

  await expect.element(page.getByRole('alert')).toHaveTextContent('common.errorBoundary.title')
  await expect.element(page.getByText('plugin.list.noInstalled')).not.toBeInTheDocument()

  list().mockImplementation(() => listOf([createPlugin('first')]))
  await retry.click()
  await expect.element(page.getByRole('button', { name: 'first', exact: true })).toBeVisible()
  await expect.element(page.getByRole('alert')).not.toBeInTheDocument()
})

it('names an empty category without asking for the plugins of the others', async () => {
  await renderPage()
  await expect.element(page.getByText('plugin.list.noInstalled')).toBeVisible()
  await page.getByRole('searchbox', { name: 'plugin.search' }).fill('missing')
  await expect.element(page.getByText('plugin.list.notFound')).toBeVisible()
  await expect.element(page.getByText('plugin.list.noInstalled')).not.toBeInTheDocument()
})

it('installs the same local package again after its installer closes', async () => {
  await renderPage()
  await expect.element(page.getByRole('button', { name: 'plugin.source.local' })).toBeVisible()
  const input = document.querySelector<HTMLInputElement>('input[type="file"]')!
  const file = new File(['package'], 'tool.difypkg', { type: 'application/octet-stream' })
  const installer = page.getByRole('dialog', { name: 'plugin.installModal.installPlugin' })

  for (let attempt = 1; attempt <= 2; attempt++) {
    await page.elementLocator(input).upload(file)
    await expect.element(installer).toBeVisible()
    // A file input that keeps its file does not report choosing the same one again.
    expect(input.files).toHaveLength(0)
    await installer.getByRole('button', { name: 'common.operation.cancel' }).click()
    await expect.element(installer).not.toBeInTheDocument()
  }
})

it('folds a running local installation into the task list when it is dismissed', async () => {
  await emulateReducedMotion(false)
  const taskTrigger = document.createElement('button')
  taskTrigger.id = 'plugin-task-trigger'
  document.body.append(taskTrigger)
  onTestFinished(() => taskTrigger.remove())
  const plugin = createPlugin('local')
  fake.console.workspaces.current.plugin.upload.pkg.post.mockImplementation(() => ({
    unique_identifier: plugin.plugin_unique_identifier,
    manifest: { ...plugin.declaration, tags: [] },
  }))
  await renderPage()
  await expect.element(page.getByRole('button', { name: 'plugin.source.local' })).toBeVisible()
  await page
    .elementLocator(document.querySelector('input[type="file"]')!)
    .upload(new File(['package'], 'local.difypkg', { type: 'application/octet-stream' }))
  const installer = page.getByRole('dialog', { name: 'plugin.installModal.installPlugin' })
  await installer.getByRole('button', { name: 'plugin.installModal.install', exact: true }).click()
  await expect
    .element(installer.getByRole('button', { name: 'plugin.installModal.installing' }))
    .toBeVisible()

  await userEvent.keyboard('{Escape}')

  expect((installer.element() as HTMLElement).style.transform).toMatch(/^translate\(.+scale\(/)
  await expect.element(installer).not.toBeInTheDocument()
  expect(fake.console.workspaces.current.plugin.install.pkg.post).toHaveBeenCalledOnce()
})
