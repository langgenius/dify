import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createToolProviderFixture } from '@/test/console/tool-provider-fixture'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { MCPList } from '../index'

const weather = createToolProviderFixture({
  id: 'mcp-weather',
  name: 'Weather MCP',
  type: 'mcp',
  label: { en_US: 'Weather MCP' },
  server_identifier: 'weather',
  server_url: 'https://weather.example.com',
  is_team_authorization: false,
})

const calendar = createToolProviderFixture({
  ...weather,
  id: 'mcp-calendar',
  name: 'Calendar MCP',
  label: { en_US: 'Calendar MCP' },
  server_identifier: 'calendar',
})

let serverProviders: (typeof weather)[] = []

const fake = setupFakeApi({
  console: {
    remoteFiles: {
      upload: {
        post: () => {
          throw apiError({ status: 400, message: 'No icon' })
        },
      },
    },
    workspaces: {
      current: {
        toolProviders: { get: () => serverProviders },
        toolProvider: {
          mcp: {
            post: () => {
              serverProviders = [weather]
              return weather
            },
            put: () => ({ result: 'success' }),
            auth: { post: () => ({ authorization_url: '' }) },
          },
        },
      },
    },
  },
})
const current = () => fake.console.workspaces.current

async function renderList(providers: (typeof weather)[]) {
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
  onTestFinished(() => {
    vi.unstubAllGlobals()
  })
  await emulateReducedMotion(false)
  serverProviders = providers
  const { wrapper: Wrapper } = createConsoleQueryWrapper({
    workspacePermissionKeys: ['mcp.manage'],
  })
  await render(
    <Wrapper>
      <MCPList layout={({ body }) => <div className="flex h-dvh flex-col">{body}</div>} />
    </Wrapper>,
  )
}

/** Records the popup's text on every frame of its exit transition. */
function recordExit(popup: Element) {
  const frames: string[] = []
  popup.addEventListener('transitionstart', (event) => {
    if (event.target !== popup || !popup.hasAttribute('data-ending-style')) return
    const sample = () => {
      if (!popup.isConnected) return
      frames.push(popup.textContent ?? '')
      requestAnimationFrame(sample)
    }
    sample()
  })
  return frames
}

it('keeps the create dialog open while the first server is saved, then authorizes it once', async () => {
  await renderList([])
  await page.getByRole('button', { name: 'tools.mcp.create.cardTitle' }).click()
  const dialog = page.getByRole('dialog', { name: 'tools.mcp.modal.title' })
  await dialog
    .getByRole('textbox', { name: 'tools.mcp.modal.serverUrl' })
    .fill('https://weather.example.com')
  // Leaving the URL field looks up its icon, which disables the submit button meanwhile.
  await dialog.getByRole('textbox', { name: 'tools.mcp.modal.name' }).fill('Weather MCP')
  await expect.poll(() => fake.console.remoteFiles.upload.post.mock.calls.length).toBe(1)
  await dialog.getByRole('textbox', { name: 'tools.mcp.modal.serverIdentifier' }).fill('weather')
  const submit = dialog.getByRole('button', { name: 'tools.mcp.modal.confirm' })
  await expect.element(submit).toBeEnabled()
  const reads = current().toolProviders.get.mock.calls.length
  const creation = hold(current().toolProvider.mcp.post)
  await submit.click()
  await creation.arrived
  await expect.element(submit).toHaveAttribute('aria-disabled', 'true')
  const exit = recordExit(dialog.element())
  creation.release()

  const detail = page.getByRole('dialog', { name: 'Weather MCP' })
  await expect.element(detail).toBeVisible()
  await expect.element(dialog).not.toBeInTheDocument()
  expect(exit.length).toBeGreaterThan(1)
  expect(current().toolProviders.get).toHaveBeenCalledTimes(reads + 1)
  await expect.poll(() => current().toolProvider.mcp.auth.post.mock.calls.length).toBe(1)
  await expect.poll(() => detail.element().contains(document.activeElement)).toBe(true)
})

it('keeps the edited server in the dialog while it closes and brings the detail back', async () => {
  await renderList([weather])
  await page.getByRole('button', { name: /Weather MCP/ }).click()
  const detail = page.getByRole('dialog', { name: 'Weather MCP' })
  await detail.getByRole('button', { name: 'common.operation.more' }).click()
  await page.getByRole('menuitem', { name: 'tools.mcp.operation.edit' }).click()
  const dialog = page.getByRole('dialog', { name: 'tools.mcp.modal.editTitle' })
  await expect.element(dialog).toBeVisible()
  await expect.element(detail).not.toBeInTheDocument()
  await expect.poll(() => dialog.element().getAnimations().length).toBe(0)
  const exit = recordExit(dialog.element())
  await dialog.getByRole('button', { name: 'tools.mcp.modal.cancel' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  expect(exit.length).toBeGreaterThan(1)
  for (const frame of exit) expect(frame).toContain('tools.mcp.modal.editTitle')
  await expect.element(detail).toBeVisible()
  expect(current().toolProvider.mcp.auth.post).not.toHaveBeenCalled()
})

it('edits the second server when it is opened while the dialog of the first one closes', async () => {
  await renderList([weather, calendar])
  // Called on the element, so the held exit transition cannot get in the way of the pointer.
  const click = (element: Element) => (element as HTMLElement).click()
  const openEdit = async (name: RegExp) => {
    const card = page.getByRole('button', { name }).element().parentElement!
    const more = { name: 'common.operation.more', includeHidden: true }
    click(page.elementLocator(card).getByRole('button', more).element())
    const edit = page.getByRole('menuitem', { name: 'tools.mcp.operation.edit' })
    await expect.element(edit).toBeInTheDocument()
    click(edit.element())
  }
  await expect.element(page.getByRole('button', { name: /Weather MCP/ })).toBeVisible()
  await openEdit(/Weather MCP/)
  const dialog = page.getByRole('dialog', { name: 'tools.mcp.modal.editTitle' })
  const name = dialog.getByRole('textbox', { name: 'tools.mcp.modal.name' })
  await expect.element(name).toHaveValue('Weather MCP')
  // Only a fully shown dialog has an exit transition to hold.
  await expect.element(dialog).toHaveStyle({ opacity: '1' })

  const closing = dialog.element()
  // Holds the exit transition so the first dialog is still on screen.
  closing.addEventListener('transitionrun', (event) => {
    if (event.target !== closing || !closing.hasAttribute('data-ending-style')) return
    for (const animation of closing.getAnimations()) animation.pause()
  })
  await dialog.getByRole('button', { name: 'tools.mcp.modal.cancel' }).click()
  await expect.element(page.elementLocator(closing)).toHaveAttribute('data-closed')
  await openEdit(/Calendar MCP/)

  await expect.element(name).toHaveValue('Calendar MCP')
  await dialog.getByRole('button', { name: 'tools.mcp.modal.save' }).click()
  await expect.poll(() => current().toolProvider.mcp.put.mock.calls.length).toBe(1)
  expect(current().toolProvider.mcp.put).toHaveBeenCalledWith({
    body: expect.objectContaining({ provider_id: 'mcp-calendar', name: 'Calendar MCP' }),
  })
})
