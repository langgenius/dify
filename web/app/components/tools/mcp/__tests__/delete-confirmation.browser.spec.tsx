import { useQuery } from '@tanstack/react-query'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { toast } from '@/app/notifications'
import { createErrorToastCaches } from '@/app/query-error-toast'
import { consoleQuery } from '@/service/console'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { createToolProviderFixture } from '@/test/console/tool-provider-fixture'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { MCPList } from '../index'

type MCPProviderFixture = ReturnType<typeof createToolProviderFixture>

const weatherProvider = createToolProviderFixture({
  id: 'mcp-weather',
  name: 'Weather MCP',
  type: 'mcp',
  label: { en_US: 'Weather MCP' },
  server_identifier: 'weather',
  server_url: 'https://weather.example.com',
  is_team_authorization: false,
})

const calendarProvider = createToolProviderFixture({
  id: 'mcp-calendar',
  name: 'Calendar MCP',
  type: 'mcp',
  label: { en_US: 'Calendar MCP' },
  server_identifier: 'calendar',
  server_url: 'https://calendar.example.com',
  is_team_authorization: false,
})

let serverProviders: MCPProviderFixture[] = []

const fake = setupFakeApi({
  console: {
    workspaces: {
      current: {
        tools: { mcp: { get: () => serverProviders } },
        toolProviders: { get: () => serverProviders },
        toolProvider: {
          mcp: {
            delete: ({ query }) => {
              serverProviders = serverProviders.filter(
                (provider) => provider.id !== query.provider_id,
              )
              return { result: 'success' }
            },
          },
        },
      },
    },
  },
})

const mcpProvidersKey = consoleQuery.workspaces.current.toolProviders.get.queryKey({
  input: { query: { type: 'mcp' } },
})

const mcpDeleteApi = () => fake.console.workspaces.current.toolProvider.mcp.delete

// Reads the catalog a deletion also waits for.
function ToolPickerObserver() {
  useQuery(consoleQuery.workspaces.current.tools.mcp.get.queryOptions())
  return null
}

async function renderMCPList(
  initialProviders: MCPProviderFixture[],
  { errorToasts = false, observeToolPicker = false } = {},
) {
  serverProviders = [...initialProviders]
  const queryClient = createConsoleQueryClient(
    errorToasts ? { caches: createErrorToastCaches() } : undefined,
  )
  const { wrapper: Wrapper } = createConsoleQueryWrapper({
    queryClient,
    workspacePermissionKeys: ['mcp.manage'],
  })
  queryClient.setQueryData(mcpProvidersKey, initialProviders)
  await render(
    <Wrapper>
      <MCPList
        layout={({ body, toolbar }) => (
          <div className="flex h-dvh flex-col">
            {toolbar}
            {body}
          </div>
        )}
      />
      {observeToolPicker && <ToolPickerObserver />}
    </Wrapper>,
  )
  return { queryClient }
}

async function openDeleteFromCard(cardName: RegExp) {
  const cardButton = page.getByRole('button', { name: cardName })
  await expect.element(cardButton).toBeVisible()
  await cardButton.hover()
  const card = cardButton.element().parentElement!
  const moreButton = page
    .elementLocator(card)
    .getByRole('button', { name: 'common.operation.more' })
  await moreButton.click()
  const removeItem = page.getByRole('menuitem', { name: 'tools.mcp.operation.remove' })
  await expect.element(removeItem).toBeVisible()
  await removeItem.click()
  const dialog = page.getByRole('alertdialog', { name: 'tools.mcp.delete' })
  await expect.element(dialog).toBeVisible()
  return { card, dialog, moreButton }
}

it('guards a pending deletion against double-click, Escape, and Cancel, preserves the target snapshot across refreshes, and focuses the adjacent card', async () => {
  const pending = hold(mcpDeleteApi())
  const { queryClient } = await renderMCPList([weatherProvider, calendarProvider])

  const { dialog } = await openDeleteFromCard(/Weather MCP/)
  await expect.element(dialog).toMatchTextContent('Weather MCP')
  const confirm = dialog.getByRole('button', { name: 'common.operation.confirm' })
  const cancel = dialog.getByRole('button', { name: 'common.operation.cancel' })

  await confirm.dblClick()
  await expect.element(confirm).toHaveAttribute('aria-disabled', 'true')
  await expect.element(cancel).toBeDisabled()

  // Rapid duplicate activation and Escape must be blocked while the request is in flight.
  await userEvent.keyboard('{Enter}')
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).toBeVisible()

  // A mid-flight catalog refresh must not unmount the dialog or swap its snapshotted target name.
  queryClient.setQueryData(mcpProvidersKey, [
    { ...weatherProvider, name: 'Renamed Mid-Flight' },
    calendarProvider,
  ])
  await expect.element(dialog).toBeVisible()
  await expect.element(dialog).toMatchTextContent('Weather MCP')

  expect(await pending.arrived).toEqual({ query: { provider_id: weatherProvider.id } })
  expect(mcpDeleteApi()).toHaveBeenCalledOnce()

  pending.release()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(page.getByRole('button', { name: /Weather MCP/ })).not.toBeInTheDocument()
  await expect.element(page.getByRole('button', { name: /Calendar MCP/ })).toHaveFocus()
})

it('keeps a rejected deletion open for retry with a single error toast and focuses the create card after the last provider is removed', async () => {
  const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
  const pending = hold(mcpDeleteApi())
  await renderMCPList([weatherProvider], { errorToasts: true })

  const { dialog } = await openDeleteFromCard(/Weather MCP/)
  const confirm = dialog.getByRole('button', { name: 'common.operation.confirm' })
  const cancel = dialog.getByRole('button', { name: 'common.operation.cancel' })

  await confirm.click()
  await expect.element(confirm).toHaveAttribute('aria-disabled', 'true')
  await pending.arrived
  pending.reject(apiError({ status: 500, message: 'Delete failed' }))

  await expect.element(dialog).toBeVisible()
  await expect.element(confirm).not.toHaveAttribute('aria-disabled', 'true')
  await expect.element(cancel).toBeEnabled()
  await expect.poll(() => errorToast.mock.calls.length).toBe(1)

  await confirm.click()
  await expect.element(dialog).not.toBeInTheDocument()
  expect(mcpDeleteApi()).toHaveBeenCalledTimes(2)
  expect(errorToast).toHaveBeenCalledOnce()
  await expect.element(page.getByRole('button', { name: /Weather MCP/ })).not.toBeInTheDocument()
  const createCard = page
    .getByRole('region', { name: 'navigation.menus.tools' })
    .getByRole('button', { name: 'tools.mcp.create.cardTitle' })
  await expect.element(createCard).toHaveFocus()
})

it('restores focus to the card menu on keyboard cancel without hover and to the list container when deleting the only provider that matches the search', async () => {
  await renderMCPList([weatherProvider, calendarProvider])
  await page.getByRole('searchbox').fill('Weather')

  const cardButton = page.getByRole('button', { name: /Weather MCP/ })
  await expect.element(cardButton).toBeVisible()
  const card = cardButton.element().parentElement!
  const listContainer = card.parentElement!.parentElement!
  const moreButton = page
    .elementLocator(card)
    .getByRole('button', { name: 'common.operation.more' })

  // Navigate with the keyboard alone so hover never keeps the card's action menu visible.
  await expect.element(page.getByRole('button', { name: /Calendar MCP/ })).not.toBeInTheDocument()
  cardButton.element().focus()
  await expect.element(cardButton).toHaveFocus()
  await userEvent.keyboard('{Tab}')
  await expect.element(moreButton).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  const removeItem = page.getByRole('menuitem', { name: 'tools.mcp.operation.remove' })
  await expect.element(removeItem).toBeVisible()
  await removeItem.click()

  const dialog = page.getByRole('alertdialog', { name: 'tools.mcp.delete' })
  await expect.element(dialog).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(moreButton).toHaveFocus()

  await userEvent.keyboard('{Enter}')
  await expect.element(removeItem).toBeVisible()
  await removeItem.click()
  await expect.element(dialog).toBeVisible()

  await dialog.getByRole('button', { name: 'common.operation.confirm' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(page.getByRole('button', { name: /Weather MCP/ })).not.toBeInTheDocument()
  await expect.element(page.elementLocator(listContainer)).toHaveFocus()
})

it('keeps the detail panel mounted while confirming, returns focus to its menu on cancel, and focuses an adjacent card after deletion', async () => {
  await renderMCPList([weatherProvider, calendarProvider])

  await page.getByRole('button', { name: /Weather MCP/ }).click()
  const drawer = page.getByRole('dialog')
  await expect.element(drawer).toBeVisible()
  const drawerMoreButton = drawer.getByRole('button', { name: 'common.operation.more' })

  await drawerMoreButton.click()
  const removeItem = page.getByRole('menuitem', { name: 'tools.mcp.operation.remove' })
  await expect.element(removeItem).toBeVisible()
  await removeItem.click()

  const confirmDialog = page.getByRole('alertdialog', { name: 'tools.mcp.delete' })
  await expect.element(confirmDialog).toBeVisible()
  // The confirmation shares the detail sheet's backdrop instead of dimming the page a second time.
  expect(document.querySelectorAll('[role="presentation"][data-open]')).toHaveLength(1)
  await userEvent.keyboard('{Escape}')
  await expect.element(confirmDialog).not.toBeInTheDocument()
  await expect.element(drawer).toBeVisible()
  await expect.element(drawerMoreButton).toHaveFocus()

  await drawerMoreButton.click()
  await expect.element(removeItem).toBeVisible()
  await removeItem.click()
  await expect.element(confirmDialog).toBeVisible()
  await confirmDialog.getByRole('button', { name: 'common.operation.confirm' }).click()

  await expect.element(confirmDialog).not.toBeInTheDocument()
  await expect.element(drawer).not.toBeInTheDocument()
  await expect.element(page.getByRole('button', { name: /Weather MCP/ })).not.toBeInTheDocument()
  await expect.element(page.getByRole('button', { name: /Calendar MCP/ })).toHaveFocus()
})

it('retries a rejected deletion from the detail panel and keeps both surfaces open until the refreshed catalog settles', async () => {
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
  onTestFinished(() => {
    vi.unstubAllGlobals()
  })
  await emulateReducedMotion(false)
  const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
  const pending = hold(mcpDeleteApi())
  await renderMCPList([weatherProvider, calendarProvider], {
    errorToasts: true,
    observeToolPicker: true,
  })

  await page.getByRole('button', { name: /Weather MCP/ }).click()
  const sheet = page.getByRole('dialog', { name: 'Weather MCP', includeHidden: true })
  await sheet.getByRole('button', { name: 'common.operation.more' }).click()
  await page.getByRole('menuitem', { name: 'tools.mcp.operation.remove' }).click()
  const confirmDialog = page.getByRole('alertdialog', { name: 'tools.mcp.delete' })
  const confirm = confirmDialog.getByRole('button', { name: 'common.operation.confirm' })
  await confirm.click()
  await pending.arrived
  await userEvent.keyboard('{Escape}')
  await expect.element(confirmDialog).toBeVisible()
  pending.reject(apiError({ status: 500, message: 'Delete failed' }))
  await expect.element(confirm).not.toHaveAttribute('aria-disabled', 'true')
  await expect.poll(() => errorToast.mock.calls.length).toBe(1)
  await expect.element(confirmDialog).toBeVisible()
  await expect.element(sheet).toBeVisible()

  const catalogRefresh = hold(fake.console.workspaces.current.tools.mcp.get)
  await confirm.click()
  await catalogRefresh.arrived
  // The list has already dropped the provider while the deletion is still settling.
  await expect
    .poll(() => document.querySelectorAll('[role="region"] [aria-haspopup="dialog"]').length)
    .toBe(1)
  expect(sheet.element()).toHaveAttribute('data-open')
  expect(confirmDialog.element()).toHaveAttribute('data-open')

  catalogRefresh.release()
  await expect.element(confirmDialog).not.toBeInTheDocument()
  await expect.element(sheet).not.toBeInTheDocument()
  await expect.element(page.getByRole('button', { name: /Calendar MCP/ })).toHaveFocus()
  expect(mcpDeleteApi()).toHaveBeenCalledTimes(2)
  expect(errorToast).toHaveBeenCalledOnce()
})
