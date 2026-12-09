import type { EndpointListItemResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { httpErrorFromResponse } from '@/service/http-error'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import EndpointList from '../endpoint-list'
import { createPluginDetail } from './endpoint-fixture'

const { request, showError } = vi.hoisted(() => ({ request: vi.fn(), showError: vi.fn() }))
vi.mock('@/service/base', () => ({ request }))
vi.mock('@/app/notifications', () => ({ toast: { error: showError } }))
vi.mock('../../readme-panel/entrance', () => ({ ReadmeEntrance: () => null }))

const detail = createPluginDetail()

const createEndpoint = (index = 1): EndpointListItemResponse => ({
  id: `ep-${index}`,
  name: `Endpoint ${index}`,
  url: 'https://api.example.com',
  enabled: true,
  created_at: '2024-01-01',
  updated_at: '2024-01-02',
  settings: { enabled: false, count: '0', token: '', retry_count: 0 },
  tenant_id: 'tenant-1',
  plugin_id: 'test-plugin',
  expired_at: '',
  hook_id: 'hook-1',
  declaration: {
    settings: detail.declaration.endpoint?.settings ?? [],
    endpoints: [
      { method: 'GET', path: '/public' },
      { method: 'POST', path: '/hidden', hidden: true },
    ],
  },
})

let endpoints: EndpointListItemResponse[]
let rejectMutation: boolean
let failAfterWrite: boolean
let mutationGate: Promise<void> | undefined
const mutations: { path: string; method: string; body: unknown }[] = []

const createEndpoints = (count: number) =>
  Array.from({ length: count }, (_, index) => createEndpoint(index + 1))

const getPageRequests = (page: number) =>
  request.mock.calls.filter(([url]) => new URL(url).searchParams.get('page') === String(page))

const renderEndpoints = () => render(<EndpointList detail={detail} />)

beforeEach(() => {
  vi.clearAllMocks()
  endpoints = [createEndpoint()]
  rejectMutation = false
  failAfterWrite = false
  mutationGate = undefined
  mutations.length = 0
  request.mockImplementation(
    async (url: string, _init: RequestInit, options: { request: Request }) => {
      const method = options.request.method
      const path = new URL(url).pathname.replace(/^.*\/workspaces/, '/workspaces')
      if (method === 'GET') {
        const params = new URL(url).searchParams
        const page = Number(params.get('page') ?? '1')
        const pageSize = Number(params.get('page_size') ?? '100')
        return Response.json({
          endpoints: endpoints.slice((page - 1) * pageSize, page * pageSize),
        })
      }
      const body: unknown = options.request.body ? await options.request.json() : undefined
      mutations.push({ path, method, body })
      await mutationGate
      if (rejectMutation && !failAfterWrite)
        throw await httpErrorFromResponse(
          Response.json({ message: 'Endpoint access denied' }, { status: 403 }),
        )
      if (path.endsWith('/enable'))
        endpoints = endpoints.map((item) => ({ ...item, enabled: true }))
      else if (path.endsWith('/disable'))
        endpoints = endpoints.map((item) => ({ ...item, enabled: false }))
      else if (method === 'DELETE') endpoints = []
      else endpoints = [{ ...createEndpoint(), name: 'Saved endpoint' }]
      if (rejectMutation)
        throw await httpErrorFromResponse(
          Response.json({ message: 'Failed after write' }, { status: 500 }),
        )
      return Response.json({ success: true })
    },
  )
})

describe('Endpoint management', () => {
  it('loads the plugin endpoints and only displays public paths', async () => {
    renderEndpoints()
    expect(await screen.findByText('Endpoint 1')).toBeInTheDocument()
    expect(screen.getByText('https://api.example.com/public')).toBeInTheDocument()
    expect(screen.queryByText('https://api.example.com/hidden')).not.toBeInTheDocument()
    const requestedURL = new URL(request.mock.calls[0]![0])
    expect(requestedURL.searchParams.get('plugin_id')).toBe('test-plugin')
    expect(requestedURL.searchParams.get('page')).toBe('1')
    expect(requestedURL.searchParams.get('page_size')).toBe('100')
  })

  it('loads the next page when the first page is full', async () => {
    const user = userEvent.setup()
    endpoints = createEndpoints(101)
    renderEndpoints()
    expect(await screen.findByText('Endpoint 100')).toBeInTheDocument()
    expect(screen.queryByText('Endpoint 101')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'plugin.detailPanel.endpointsLoadMore' }))
    expect(await screen.findByText('Endpoint 101')).toBeInTheDocument()
    expect(getPageRequests(2)).toHaveLength(1)
  })

  it('hides Load more after an empty second page without requesting it again', async () => {
    const user = userEvent.setup()
    endpoints = createEndpoints(100)
    renderEndpoints()
    await user.click(
      await screen.findByRole('button', { name: 'plugin.detailPanel.endpointsLoadMore' }),
    )
    await waitFor(() =>
      expect(
        screen.queryByRole('button', { name: 'plugin.detailPanel.endpointsLoadMore' }),
      ).not.toBeInTheDocument(),
    )
    expect(getPageRequests(2)).toHaveLength(1)
  })

  it('shows no Load more button when the first page is not full', async () => {
    endpoints = createEndpoints(50)
    renderEndpoints()
    expect(await screen.findByText('Endpoint 50')).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'plugin.detailPanel.endpointsLoadMore' }),
    ).not.toBeInTheDocument()
    expect(getPageRequests(2)).toHaveLength(0)
  })

  it('creates through the canonical route and refreshes the list', async () => {
    const user = userEvent.setup()
    endpoints = []
    renderEndpoints()
    await user.click(
      await screen.findByRole('button', { name: 'plugin.detailPanel.endpointModalTitle' }),
    )
    await user.clear(screen.getByPlaceholderText('Endpoint Name'))
    await user.type(screen.getByPlaceholderText('Endpoint Name'), 'Saved endpoint')
    await user.click(screen.getByRole('button', { name: 'common.operation.save' }))
    expect(await screen.findByText('Saved endpoint')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(mutations).toEqual([
      {
        path: '/workspaces/current/endpoints',
        method: 'POST',
        body: {
          plugin_unique_identifier: 'test-uid',
          name: 'Saved endpoint',
          settings: { enabled: false, count: '0', token: '' },
        },
      },
    ])
  })

  it('preserves the server reason when endpoint creation fails', async () => {
    const user = userEvent.setup()
    endpoints = []
    rejectMutation = true
    renderEndpoints()
    await user.click(
      await screen.findByRole('button', { name: 'plugin.detailPanel.endpointModalTitle' }),
    )
    await user.type(screen.getByPlaceholderText('Endpoint Name'), 'New endpoint')
    await user.click(screen.getByRole('button', { name: 'common.operation.save' }))
    await waitFor(() => expect(showError).toHaveBeenCalledExactlyOnceWith('Endpoint access denied'))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })

  it('updates through the canonical item route without dropping falsy settings', async () => {
    const user = userEvent.setup()
    renderEndpoints()
    await user.click(
      await screen.findByRole('button', { name: 'common.operation.edit Endpoint 1' }),
    )
    await user.clear(screen.getByPlaceholderText('Endpoint Name'))
    await user.type(screen.getByPlaceholderText('Endpoint Name'), 'Saved endpoint')
    await user.click(screen.getByRole('button', { name: 'common.operation.save' }))
    expect(await screen.findByText('Saved endpoint')).toBeInTheDocument()
    expect(mutations).toEqual([
      {
        path: '/workspaces/current/endpoints/ep-1',
        method: 'PATCH',
        body: {
          name: 'Saved endpoint',
          settings: { enabled: false, count: '0', token: '', retry_count: 0 },
        },
      },
    ])
  })

  it('keeps enabled state when disabling is cancelled, then follows refetched state after confirm', async () => {
    const user = userEvent.setup()
    renderEndpoints()
    await user.click(await screen.findByRole('switch', { name: 'Endpoint 1' }))
    await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))
    expect(screen.getByRole('switch')).toHaveAttribute('aria-checked', 'true')
    expect(mutations).toHaveLength(0)
    await user.click(screen.getByRole('switch'))
    await user.click(screen.getByRole('button', { name: 'common.operation.confirm' }))
    await waitFor(() => expect(screen.getByRole('switch')).toHaveAttribute('aria-checked', 'false'))
    await user.click(screen.getByRole('switch'))
    await waitFor(() => expect(screen.getByRole('switch')).toHaveAttribute('aria-checked', 'true'))
    expect(mutations.map(({ path, body }) => ({ path, body }))).toEqual([
      { path: '/workspaces/current/endpoints/disable', body: { endpoint_id: 'ep-1' } },
      { path: '/workspaces/current/endpoints/enable', body: { endpoint_id: 'ep-1' } },
    ])
  })

  it('deletes through the canonical route and refreshes the empty state', async () => {
    const user = userEvent.setup()
    renderEndpoints()
    const trigger = await screen.findByRole('button', {
      name: 'common.operation.delete Endpoint 1',
    })
    await user.click(trigger)
    await user.click(screen.getByRole('button', { name: 'common.operation.confirm' }))
    expect(await screen.findByText('plugin.detailPanel.endpointsEmpty')).toBeInTheDocument()
    expect(mutations).toEqual([
      { path: '/workspaces/current/endpoints/ep-1', method: 'DELETE', body: undefined },
    ])
  })

  const setupPendingFailedMutation = async (
    openAction: (user: ReturnType<typeof userEvent.setup>) => Promise<void>,
    actionName: string,
  ) => {
    const user = userEvent.setup()
    let settle: () => void = () => {}
    mutationGate = new Promise<void>((resolve) => {
      settle = resolve
    })
    rejectMutation = true
    renderEndpoints()
    await openAction(user)
    const submit = screen.getByRole('button', { name: actionName })
    await user.click(submit)
    await waitFor(() => expect(submit).toHaveAttribute('aria-disabled', 'true'))
    expect(submit).toHaveFocus()
    expect(submit).not.toBeDisabled()
    await user.click(submit)
    expect(mutations).toHaveLength(1)
    await act(async () => {
      settle()
    })
    await waitFor(() => expect(showError).toHaveBeenCalledExactlyOnceWith('Endpoint access denied'))
    expect(screen.getByRole('button', { name: actionName })).not.toHaveAttribute(
      'aria-disabled',
      'true',
    )
    return user
  }

  it('blocks duplicate edit while pending and retains the failed draft for retry', async () => {
    const user = await setupPendingFailedMutation(async (activeUser) => {
      await activeUser.click(
        await screen.findByRole('button', { name: 'common.operation.edit Endpoint 1' }),
      )
      await activeUser.clear(screen.getByPlaceholderText('Endpoint Name'))
      await activeUser.type(screen.getByPlaceholderText('Endpoint Name'), 'Saved endpoint')
    }, 'common.operation.save')
    expect(screen.getByPlaceholderText('Endpoint Name')).toHaveValue('Saved endpoint')

    rejectMutation = false
    await user.click(screen.getByRole('button', { name: 'common.operation.save' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(mutations).toHaveLength(2)
  })

  it.each(['disable', 'delete'] as const)(
    'blocks duplicate %s while pending and retains the failed action for retry',
    async (action) => {
      const user = await setupPendingFailedMutation(async (activeUser) => {
        if (action === 'disable') await activeUser.click(await screen.findByRole('switch'))
        else
          await activeUser.click(
            await screen.findByRole('button', { name: `common.operation.${action} Endpoint 1` }),
          )
      }, 'common.operation.confirm')
      expect(screen.getByRole('alertdialog')).toBeInTheDocument()

      rejectMutation = false
      await user.click(screen.getByRole('button', { name: 'common.operation.confirm' }))
      await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
      expect(mutations).toHaveLength(2)
    },
  )

  it('refreshes a committed write after an error while preserving the editable form', async () => {
    const user = userEvent.setup()
    rejectMutation = true
    failAfterWrite = true
    renderEndpoints()
    await user.click(
      await screen.findByRole('button', { name: 'common.operation.edit Endpoint 1' }),
    )
    await user.clear(screen.getByPlaceholderText('Endpoint Name'))
    await user.type(screen.getByPlaceholderText('Endpoint Name'), 'Submitted name')
    await user.click(screen.getByRole('button', { name: 'common.operation.save' }))

    await waitFor(() => expect(showError).toHaveBeenCalled())
    expect(await screen.findByText('Saved endpoint')).toBeInTheDocument()
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(screen.getByPlaceholderText('Endpoint Name')).toHaveValue('Submitted name')
    expect(mutations).toHaveLength(1)
  })
})
