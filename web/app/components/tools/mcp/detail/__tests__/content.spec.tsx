import type { ComponentProps } from 'react'
import type { openOAuthPopup } from '@/hooks/use-oauth'
import type { consoleClient } from '@/service/console'
import { Sheet, SheetContent } from '@langgenius/dify-ui/sheet'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createToolProviderFixture } from '@/test/console/tool-provider-fixture'
import { createDeferred } from '@/test/deferred'
import { createMcpProviderFixture } from '@/test/fixtures/mcp'
import MCPDetailContent from '../content'

const getTools =
  vi.fn<typeof consoleClient.workspaces.current.toolProvider.mcp.tools.byProviderId.get>()
const updateTools =
  vi.fn<typeof consoleClient.workspaces.current.toolProvider.mcp.update.byProviderId.get>()
const authorize = vi.fn<typeof consoleClient.workspaces.current.toolProvider.mcp.auth.post>()
const { openOAuth } = vi.hoisted(() => ({ openOAuth: vi.fn<typeof openOAuthPopup>() }))

// Keep the independently tested popup lifecycle outside this detail interaction.
vi.mock('@/hooks/use-oauth', () => ({ openOAuthPopup: openOAuth }))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.toolProvider.mcp.tools.byProviderId.get': (input) => getTools(input),
      'workspaces.current.toolProvider.mcp.update.byProviderId.get': (input) => updateTools(input),
      'workspaces.current.toolProvider.mcp.auth.post': (input) => authorize(input),
    }),
  }
})

const toolsResponse = (...names: string[]) =>
  createToolProviderFixture({
    id: 'mcp-1',
    type: 'mcp',
    tools: names.map((name) => ({
      name,
      author: 'MCP',
      label: { en_US: name },
      description: { en_US: `${name} description` },
      parameters: [],
    })),
  })
const providerToolsKey =
  consoleQuery.workspaces.current.toolProvider.mcp.tools.byProviderId.get.queryKey({
    input: { params: { provider_id: 'mcp-1' } },
  })
const mcpToolsKey = consoleQuery.workspaces.current.tools.mcp.get.queryKey()
const mcpProvidersKey = consoleQuery.workspaces.current.toolProviders.get.queryKey({
  input: { query: { type: 'mcp' } },
})

const setup = ({
  props = {},
  canManage = true,
  tools = toolsResponse(),
}: {
  props?: Partial<ComponentProps<typeof MCPDetailContent>>
  canManage?: boolean
  tools?: ReturnType<typeof toolsResponse> | null
} = {}) => {
  const { wrapper, queryClient } = createConsoleQueryWrapper({
    workspacePermissionKeys: canManage ? ['mcp.manage'] : [],
  })
  if (tools) queryClient.setQueryData(providerToolsKey, tools)
  queryClient.setQueryData(mcpToolsKey, [])
  queryClient.setQueryData(mcpProvidersKey, [])
  const onAuthorizeStarted = vi.fn()
  const onEdit = vi.fn()
  const onDeleted = vi.fn()
  const onHide = vi.fn()
  const view = render(
    <Sheet
      open
      onOpenChange={(open) => {
        if (!open) onHide()
      }}
    >
      <SheetContent className="w-100">
        <MCPDetailContent
          detail={createMcpProviderFixture()}
          authorizeOnOpen={false}
          onAuthorizeStarted={onAuthorizeStarted}
          onEdit={onEdit}
          onDeleted={onDeleted}
          getAdjacentCards={() => []}
          {...props}
        />
      </SheetContent>
    </Sheet>,
    { wrapper },
  )
  return {
    ...view,
    queryClient,
    isListRefreshed: () => !!queryClient.getQueryState(mcpProvidersKey)?.isInvalidated,
    onAuthorizeStarted,
    onEdit,
    onDeleted,
    onHide,
    user: userEvent.setup(),
  }
}
const button = (name: string) => screen.getByRole('button', { name })

beforeEach(() => {
  getTools.mockReset().mockResolvedValue(toolsResponse('refreshed-tool'))
  updateTools.mockReset().mockResolvedValue(toolsResponse('refreshed-tool'))
  authorize.mockReset().mockResolvedValue({ result: 'success' })
  openOAuth.mockReset().mockReturnValue(null)
})

afterEach(() => vi.unstubAllGlobals())

describe('MCP detail tools', () => {
  it('uses the tool artwork for a broken logo while preserving a chosen emoji', () => {
    const { unmount } = setup({
      props: { detail: createMcpProviderFixture({ icon: '/missing.svg' }) },
    })
    const dialog = screen.getByRole('dialog')
    fireEvent.error(dialog.querySelector('img')!)
    expect(dialog.querySelector('[data-category="tool"]')).toBeVisible()
    unmount()
    setup({
      props: {
        detail: createMcpProviderFixture({ icon: { content: '🚀', background: '#123456' } }),
      },
    })
    expect(screen.getByText('🚀')).toHaveStyle({ background: '#123456' })
  })

  it('loads the server tools through the real query and renders their names and descriptions', async () => {
    const pending = createDeferred<ReturnType<typeof toolsResponse>>()
    getTools.mockReturnValueOnce(pending.promise)
    setup({ tools: null })
    expect(screen.getByText('tools.mcp.gettingTools')).toBeInTheDocument()
    await act(async () => pending.resolve(toolsResponse('search', 'fetch')))
    expect(await screen.findByRole('button', { name: 'search' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'fetch' })).toBeInTheDocument()
    expect(screen.getByText('search description')).toBeInTheDocument()
    expect(getTools).toHaveBeenCalledWith({ params: { provider_id: 'mcp-1' } })
    expect(screen.queryByText('tools.mcp.gettingTools')).not.toBeInTheDocument()
  })

  it('keeps the tools on screen while they refresh in the background', async () => {
    const pending = createDeferred<ReturnType<typeof toolsResponse>>()
    getTools.mockReturnValueOnce(pending.promise)
    const { queryClient } = setup({ tools: toolsResponse('old-tool') })
    act(() => void queryClient.invalidateQueries({ queryKey: providerToolsKey }))
    await waitFor(() => expect(getTools).toHaveBeenCalledOnce())
    expect(screen.getByRole('button', { name: 'old-tool' })).toBeInTheDocument()
    expect(screen.queryByText('tools.mcp.gettingTools')).not.toBeInTheDocument()
    await act(async () => pending.resolve(toolsResponse('new-tool')))
    expect(await screen.findByRole('button', { name: 'new-tool' })).toBeInTheDocument()
  })

  it('offers to retry when the tools fail to load instead of reporting none', async () => {
    getTools.mockRejectedValueOnce(new Error('Unavailable'))
    const { user } = setup({ tools: null })
    expect(await screen.findByRole('alert')).toHaveTextContent('common.errorBoundary.title')
    expect(screen.queryByText('tools.mcp.toolsEmpty')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'tools.mcp.getTools' })).not.toBeInTheDocument()
    await user.click(button('common.operation.retry'))
    expect(await screen.findByRole('button', { name: 'refreshed-tool' })).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(updateTools).not.toHaveBeenCalled()
  })

  it('fetches tools from the authorized empty state', async () => {
    const { user, isListRefreshed } = setup()
    expect(screen.getByText('tools.mcp.toolsEmpty')).toBeInTheDocument()
    await user.click(button('tools.mcp.getTools'))
    expect(await screen.findByRole('button', { name: 'refreshed-tool' })).toBeInTheDocument()
    expect(updateTools).toHaveBeenCalledWith({ params: { provider_id: 'mcp-1' } })
    expect(isListRefreshed()).toBe(true)
  })

  it('refreshes the list and invalidates the provider catalog after a confirmed update', async () => {
    const pending = createDeferred<Awaited<ReturnType<typeof updateTools>>>()
    const refetched = createDeferred<ReturnType<typeof toolsResponse>>()
    updateTools.mockReturnValueOnce(pending.promise)
    getTools.mockReturnValueOnce(refetched.promise)
    const { user, isListRefreshed, queryClient } = setup({ tools: toolsResponse('old-tool') })
    await user.click(button('tools.mcp.update'))
    expect(updateTools).not.toHaveBeenCalled()
    await user.click(button('common.operation.confirm'))
    expect(await screen.findByText('tools.mcp.updateTools')).toBeInTheDocument()
    expect(isListRefreshed()).toBe(false)
    await act(async () => pending.resolve(toolsResponse('refreshed-tool')))
    await waitFor(() => expect(getTools).toHaveBeenCalledOnce())
    expect(screen.getByText('tools.mcp.updateTools')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'old-tool' })).not.toBeInTheDocument()
    await act(async () => refetched.resolve(toolsResponse('refreshed-tool')))
    expect(await screen.findByRole('button', { name: 'refreshed-tool' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'old-tool' })).not.toBeInTheDocument()
    expect(updateTools).toHaveBeenCalledWith({ params: { provider_id: 'mcp-1' } })
    expect(queryClient.getQueryState(mcpToolsKey)?.isInvalidated).toBe(true)
    expect(isListRefreshed()).toBe(true)
  })

  it('keeps the existing tools when an update is cancelled', async () => {
    const { user } = setup({ tools: toolsResponse('old-tool') })
    await user.click(button('tools.mcp.update'))
    await user.click(button('common.operation.cancel'))
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    expect(screen.getByRole('button', { name: 'old-tool' })).toBeInTheDocument()
    expect(updateTools).not.toHaveBeenCalled()
    expect(getTools).not.toHaveBeenCalled()
  })
})

describe('MCP authorization', () => {
  it.each([false, true])(
    'authorizes or reauthorizes and refreshes tools (previously authorized=%s)',
    async (authorized) => {
      const pending = createDeferred<Awaited<ReturnType<typeof authorize>>>()
      authorize.mockReturnValueOnce(pending.promise)
      const { user, onAuthorizeStarted, isListRefreshed } = setup({
        props: { detail: createMcpProviderFixture({ is_team_authorization: authorized }) },
      })
      await user.click(button(authorized ? 'tools.auth.authorized' : 'tools.mcp.authorize'))
      expect(await screen.findByRole('button', { name: 'tools.mcp.authorizing' })).toBeDisabled()
      expect(authorize).toHaveBeenCalledWith({ body: { provider_id: 'mcp-1' } })
      expect(onAuthorizeStarted).toHaveBeenCalledOnce()
      expect(updateTools).not.toHaveBeenCalled()
      await act(async () => pending.resolve({ result: 'success' }))
      await waitFor(() => expect(isListRefreshed()).toBe(true))
      expect(updateTools).toHaveBeenCalledWith({ params: { provider_id: 'mcp-1' } })
      expect(
        screen.queryByRole('button', { name: 'tools.mcp.authorizing' }),
      ).not.toBeInTheDocument()
    },
  )

  it('starts initial authorization when requested by the parent', async () => {
    const { onAuthorizeStarted, isListRefreshed } = setup({
      props: {
        detail: createMcpProviderFixture({ is_team_authorization: false }),
        authorizeOnOpen: true,
      },
    })
    await waitFor(() => expect(isListRefreshed()).toBe(true))
    expect(authorize).toHaveBeenCalledWith({ body: { provider_id: 'mcp-1' } })
    expect(onAuthorizeStarted).toHaveBeenCalledOnce()
  })

  it('refreshes tools when authorization completes after the detail closes', async () => {
    const pending = createDeferred<Awaited<ReturnType<typeof authorize>>>()
    authorize.mockReturnValueOnce(pending.promise)
    const { user, unmount } = setup({
      props: { detail: createMcpProviderFixture({ is_team_authorization: false }) },
    })
    await user.click(button('tools.mcp.authorize'))
    await waitFor(() => expect(authorize).toHaveBeenCalledOnce())
    unmount()
    await act(async () => pending.resolve({ result: 'success' }))
    await waitFor(() =>
      expect(updateTools).toHaveBeenCalledWith({ params: { provider_id: 'mcp-1' } }),
    )
  })

  it('refreshes the provider list after a failed authorization', async () => {
    authorize.mockRejectedValueOnce(new Error('Refused'))
    const { user, isListRefreshed } = setup({
      props: { detail: createMcpProviderFixture({ is_team_authorization: false }) },
    })
    await user.click(button('tools.mcp.authorize'))
    await waitFor(() => expect(isListRefreshed()).toBe(true))
    expect(updateTools).not.toHaveBeenCalled()
  })

  it('refreshes tools after the OAuth popup completes', async () => {
    authorize.mockResolvedValueOnce({ authorization_url: 'https://oauth.example.com' })
    const { user, isListRefreshed } = setup({
      props: { detail: createMcpProviderFixture({ is_team_authorization: false }) },
    })
    await user.click(button('tools.mcp.authorize'))
    await waitFor(() =>
      expect(openOAuth).toHaveBeenCalledWith('https://oauth.example.com', expect.any(Function)),
    )
    expect(updateTools).not.toHaveBeenCalled()
    const [, complete] = openOAuth.mock.calls[0]!
    await act(async () => complete())
    await waitFor(() => expect(isListRefreshed()).toBe(true))
    expect(updateTools).toHaveBeenCalledWith({ params: { provider_id: 'mcp-1' } })
  })

  it.each([false, true])(
    'keeps management and authorization read-only without permission (authorized=%s)',
    async (authorized) => {
      const { user } = setup({
        canManage: false,
        props: { detail: createMcpProviderFixture({ is_team_authorization: authorized }) },
      })
      expect(screen.getByRole('dialog', { name: 'Existing Server' })).toBeInTheDocument()
      expect(
        screen.queryByRole('button', { name: 'common.operation.more' }),
      ).not.toBeInTheDocument()
      const authorizeButton = button(authorized ? 'tools.auth.authorized' : 'tools.mcp.authorize')
      expect(authorizeButton).toBeDisabled()
      await user.click(authorizeButton)
      expect(authorize).not.toHaveBeenCalled()
    },
  )
})

describe('MCP detail actions', () => {
  it('requests editing for the current provider', async () => {
    const { user, onEdit } = setup()
    await user.click(button('common.operation.more'))
    await user.click(screen.getByRole('menuitem', { name: 'tools.mcp.operation.edit' }))
    expect(onEdit).toHaveBeenCalledWith('mcp-1')
  })

  it('closes the provider detail', async () => {
    const { user, onHide } = setup()
    await user.click(button('common.operation.close'))
    expect(onHide).toHaveBeenCalledOnce()
  })

  it('copies the provider identifier', async () => {
    vi.stubGlobal('isSecureContext', true)
    const { user } = setup()
    await user.click(button('existing-server tools.mcp.identifier'))
    expect(await navigator.clipboard.readText()).toBe('existing-server')
  })
})
