import type { AppInfoDialogHandles } from '../app-info-dialog-handles'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { consoleQuery } from '@/service/console'
import { createMutationInvalidation } from '@/service/console/mutation-invalidation'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/render'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { mockEmojiData } from '@/test/emoji-picker'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { createAppInfoDialogHandles } from '../app-info-dialog-handles'
import { AppInfoDialogs } from '../app-info-dialogs'

const navigation = createTestNavigation()
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  navigation,
)

const service = vi.hoisted(() => ({
  request: vi.fn(),
  emit: vi.fn(),
  exportWorkflow: vi.fn(),
  exportApp: vi.fn(),
  notify: vi.fn(),
}))
vi.mock('@/app/notifications', () => ({
  toast: { error: service.notify, success: service.notify },
}))
vi.mock('@/app/components/app/use-export-app-dsl', () => ({
  useExportWorkflowAppDsl: () => ({
    exportWorkflowAppDsl: service.exportWorkflow,
    isExporting: false,
    reset: vi.fn(),
  }),
  useExportAppDsl: () => ({ exportAppDsl: service.exportApp, isExporting: false, reset: vi.fn() }),
}))
vi.mock('@/service/base', () => ({ request: (...args: unknown[]) => service.request(...args) }))
// boundary: bootstrap configuration may refetch while a dialog is closing.
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'systemFeatures.get': async () =>
        createSystemFeaturesFixture({ deployment_edition: 'COMMUNITY', rbac_enabled: false }),
    }),
  }
})
vi.mock('@/app/components/workflow/collaboration/core/websocket-manager', () => ({
  webSocketClient: { getSocket: () => ({ emit: service.emit }) },
}))

const app = createAppDetailFixture({
  name: 'Test app',
  description: 'Saved description',
  mode: 'workflow',
  icon_type: 'emoji',
  icon: '🚀',
  icon_background: '#FFEAD5',
  permission_keys: ['app.acl.view_layout'],
})
type Operation = keyof AppInfoDialogHandles

function OperationsEntry({ operation }: { operation: Operation }) {
  const [handles] = useState(createAppInfoDialogHandles)
  return (
    <>
      <button
        onClick={() =>
          operation === 'export'
            ? handles.export.openWithPayload(null)
            : handles[operation].open(null)
        }
      >
        Open operation
      </button>
      <AppInfoDialogs appDetail={app} handles={handles} />
    </>
  )
}
const openOperation = () =>
  act(async () => {
    screen.getByRole('button', { name: 'Open operation' }).click()
  })
const render = (ui: React.ReactElement) =>
  renderWithConsoleQuery(ui, {
    queryClient: createConsoleQueryClient(),
    systemFeatures: { deployment_edition: 'COMMUNITY', rbac_enabled: false },
  })

beforeEach(() => {
  service.notify.mockReset()
  navigation.router.replace.mockReset()
  navigation.router.push.mockReset()
  service.emit.mockReset()
  service.request.mockReset()
  service.exportApp.mockReset()
  service.exportWorkflow.mockReset()
})

it.each(['edit', 'duplicate'] as const)(
  'separates the %s app name and icon within their named group',
  async (operation) => {
    render(<OperationsEntry operation={operation} />)
    await openOperation()
    const group = await screen.findByRole('group', { name: 'app.newApp.captionName' })
    expect(within(group).getByRole('textbox', { name: 'app.newApp.name' })).toBeRequired()
    expect(within(group).getByRole('button', { name: 'app.iconPicker.title' })).toBeEnabled()
  },
)

it('keeps the edit draft on failure, guards pending dismissal and closes only after a successful save', async () => {
  const user = userEvent.setup()
  let reject: (error: Error) => void = () => {}
  service.request.mockImplementationOnce(
    () =>
      new Promise((_resolve, rejectRequest) => {
        reject = rejectRequest
      }),
  )
  render(<OperationsEntry operation="edit" />)
  await openOperation()
  const name = await screen.findByRole('textbox', { name: 'app.newApp.name' })
  await user.clear(name)
  await user.type(name, 'Retried name')
  await user.click(screen.getByRole('button', { name: /common.operation.save/ }))
  await waitFor(() => expect(service.request).toHaveBeenCalledTimes(1))
  expect(name).toHaveAttribute('readonly')
  await user.keyboard('{Escape}')
  expect(screen.getByRole('dialog')).toBeInTheDocument()
  await act(async () => reject(new Error('Unavailable')))
  await waitFor(() => expect(name).not.toHaveAttribute('readonly'))
  expect(name).toHaveValue('Retried name')
  service.request.mockResolvedValueOnce(Response.json({ ...app, name: 'Retried name' }))
  await user.click(screen.getByRole('button', { name: /common.operation.save/ }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
})

it('keeps the edit draft after an outside press and still allows explicit cancellation', async () => {
  const user = userEvent.setup()
  render(<OperationsEntry operation="edit" />)
  await openOperation()
  const name = await screen.findByRole('textbox', { name: 'app.newApp.name' })
  await user.clear(name)
  await user.type(name, 'Unsaved draft')
  await user.click(document.body)
  expect(screen.getByRole('dialog')).toBeInTheDocument()
  expect(name).toHaveValue('Unsaved draft')
  expect(service.request).not.toHaveBeenCalled()
  await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
})

it('discards a cancelled draft and initializes the next edit session from saved data', async () => {
  const user = userEvent.setup()
  render(<OperationsEntry operation="edit" />)
  await openOperation()
  const name = await screen.findByRole('textbox', { name: 'app.newApp.name' })
  await user.clear(name)
  await user.type(name, 'Discarded')
  await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  await user.click(screen.getByRole('button', { name: 'Open operation' }))
  expect(await screen.findByRole('textbox', { name: 'app.newApp.name' })).toHaveValue(app.name)
})

it('keeps the duplicate name after a failed copy', async () => {
  const user = userEvent.setup()
  service.request.mockRejectedValueOnce(new Error('Unavailable'))
  render(<OperationsEntry operation="duplicate" />)
  await openOperation()
  const name = await screen.findByRole('textbox', { name: 'app.newApp.name' })
  await user.clear(name)
  await user.type(name, 'Copy draft{Enter}')
  await waitFor(() => expect(service.request).toHaveBeenCalledTimes(1))
  await waitFor(() => expect(name).not.toHaveAttribute('readonly'))
  expect(name).toHaveValue('Copy draft')
  expect(screen.getByRole('dialog')).toBeInTheDocument()
})

it('retains deletion confirmation after failure and prevents repeated submission while pending', async () => {
  const user = userEvent.setup()
  let reject: (error: Error) => void = () => {}
  service.request.mockImplementationOnce(
    () =>
      new Promise((_resolve, rejectRequest) => {
        reject = rejectRequest
      }),
  )
  render(<OperationsEntry operation="delete" />)
  await openOperation()
  await user.click(screen.getByRole('button', { name: 'common.operation.fill' }))
  await user.click(screen.getByRole('button', { name: 'common.operation.confirm' }))
  await waitFor(() => expect(service.request).toHaveBeenCalledTimes(1))
  await user.click(screen.getByRole('button', { name: 'common.operation.confirm' }))
  expect(service.request).toHaveBeenCalledTimes(1)
  await user.keyboard('{Escape}')
  expect(screen.getByRole('alertdialog')).toBeInTheDocument()
  await act(async () => reject(new Error('Unavailable')))
  await waitFor(() =>
    expect(screen.getByRole('button', { name: 'common.operation.cancel' })).not.toBeDisabled(),
  )
  expect(screen.getByRole('textbox')).toHaveValue(app.name)
  expect(navigation.router.replace).not.toHaveBeenCalled()
})

it('submits the secret choice and keeps the export confirmation open after a failed download', async () => {
  const user = userEvent.setup()
  service.exportWorkflow.mockResolvedValue({
    status: 'confirmation-required',
    secretEnvList: [{ name: 'API_TOKEN', value: 'masked', value_type: 'secret' }],
  })
  service.exportApp.mockResolvedValue({ status: 'failed' })
  render(<OperationsEntry operation="export" />)
  await openOperation()
  await user.click(screen.getByRole('button', { name: 'common.operation.confirm' }))
  const dialog = await screen.findByRole('alertdialog', { name: 'app.exportSecret.title' })
  await user.click(within(dialog).getByRole('checkbox'))
  await user.click(within(dialog).getByRole('button', { name: 'app.exportSecret.title' }))
  await waitFor(() =>
    expect(service.exportApp).toHaveBeenCalledWith({
      appId: app.id,
      appName: app.name,
      includeSecret: true,
      feedback: 'dialog',
    }),
  )
  expect(dialog).toBeInTheDocument()
})

it.each(['edit', 'duplicate', 'switchApp', 'delete', 'importDSL'] as const)(
  'focuses the input control when opening %s',
  async (operation) => {
    const user = userEvent.setup()
    render(<OperationsEntry operation={operation} />)
    await user.click(screen.getByRole('button', { name: 'Open operation' }))
    const dialog = screen.getByRole(operation === 'delete' ? 'alertdialog' : 'dialog')
    const target =
      operation === 'importDSL'
        ? within(dialog).getByRole('button', { name: 'app.dslUploader.browse' })
        : within(dialog).getByRole(
            'textbox',
            operation === 'delete' ? {} : { name: 'app.newApp.name' },
          )
    await waitFor(() => expect(target).toHaveFocus())
  },
)

it('preserves the selected import file while opening and cancelling its nested backup dialog', async () => {
  const user = userEvent.setup()
  render(<OperationsEntry operation="importDSL" />)
  await user.click(screen.getByRole('button', { name: 'Open operation' }))
  const input = document.querySelector<HTMLInputElement>('input[type="file"]')!
  await user.upload(input, new File(['workflow: {}'], 'draft.yaml', { type: 'application/yaml' }))
  await user.click(screen.getByRole('button', { name: 'workflow.common.backupCurrentDraft' }))
  expect(screen.getByRole('alertdialog')).toBeInTheDocument()
  await user.keyboard('{Escape}')
  await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
  expect(screen.getByText('draft.yaml')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'workflow.common.backupCurrentDraft' })).toHaveFocus()
  await user.click(screen.getByRole('button', { name: 'app.newApp.Cancel' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  await user.click(screen.getByRole('button', { name: 'Open operation' }))
  expect(screen.queryByText('draft.yaml')).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'workflow.common.overwriteAndImport' })).toBeDisabled()
})

it('validates the edit form and submits current values after choosing an icon', async () => {
  const user = userEvent.setup()
  service.request.mockResolvedValueOnce(Response.json(app))
  render(<OperationsEntry operation="edit" />)
  await openOperation()
  const name = await screen.findByRole('textbox', { name: 'app.newApp.name' })
  await user.clear(name)
  await user.keyboard('{Enter}')
  expect(service.request).not.toHaveBeenCalled()
  await user.type(name, 'Edited name')
  await user.click(screen.getByRole('button', { name: 'app.iconPicker.title' }))
  await user.click(await screen.findByRole('radio', { name: 'app.iconPicker.color.green' }))
  await user.click(screen.getByRole('button', { name: /iconPicker\.ok/ }))
  await waitFor(() =>
    expect(screen.queryByPlaceholderText('app.iconPicker.search')).not.toBeInTheDocument(),
  )
  expect(service.request).not.toHaveBeenCalled()
  await user.click(name)
  await user.keyboard('{Enter}')
  await waitFor(() => expect(service.request).toHaveBeenCalledTimes(1))
  const request = service.request.mock.calls.at(0)?.[2]?.request
  expect(request).toBeInstanceOf(Request)
  const payload = await request.json()
  expect(payload).toMatchObject({
    name: 'Edited name',
    description: 'Saved description',
    icon_background: '#F3FEE7',
  })
  expect(payload.max_active_requests).not.toBeNull()
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
})

mockEmojiData()

const appListKeys = () => [
  consoleQuery.apps.get.key({ type: 'query' }),
  consoleQuery.apps.starred.get.key({ type: 'query' }),
  consoleQuery.apps.recent.get.key({ type: 'query' }),
]

// Like the app's client: the policy waits for the edited lists, the fallback refreshes the rest.
function createInvalidatingClient() {
  const queryClient = createConsoleQueryClient({ invalidation: createMutationInvalidation() })
  for (const queryKey of appListKeys()) queryClient.setQueryData(queryKey, { data: [] })
  return queryClient
}

it.each(['duplicate', 'delete'] as const)(
  'preserves shared cache invalidation after a successful %s',
  async (operation) => {
    const user = userEvent.setup()
    const queryClient = createInvalidatingClient()
    const refetchFeatures = vi.fn(() => Response.json(createFeaturesFixture()))
    // Copy invalidates the mounted quota query. Finish its refetch here so a cold
    // features contract cannot consume the next test's one-shot mutation response.
    service.request.mockImplementation(
      (url: string, _init: unknown, { request }: { request: Request }) => {
        const path = new URL(url).pathname
        if (request.method === 'GET' && path === '/console/api/features') return refetchFeatures()
        if (
          operation === 'duplicate' &&
          request.method === 'POST' &&
          path === `/console/api/apps/${app.id}/copy`
        )
          return Response.json(app)
        if (
          operation === 'delete' &&
          request.method === 'DELETE' &&
          path === `/console/api/apps/${app.id}`
        )
          return Response.json({ result: 'success' })
        throw new Error(`Unexpected request: ${request.method} ${path}`)
      },
    )
    renderWithConsoleQuery(<OperationsEntry operation={operation} />, {
      queryClient,
      systemFeatures: { deployment_edition: 'COMMUNITY', rbac_enabled: false },
    })
    await openOperation()
    if (operation === 'delete')
      await user.click(screen.getByRole('button', { name: 'common.operation.fill' }))
    await user.click(
      screen.getByRole('button', {
        name: operation === 'delete' ? 'common.operation.confirm' : /app.duplicate/,
      }),
    )
    await waitFor(() =>
      expect(navigation.router.replace).toHaveBeenCalledWith(
        operation === 'delete' ? '/apps' : `/app/${app.id}/workflow`,
      ),
    )
    // The quota and the app lists refresh; a copy's mounted quota refetches.
    await waitFor(() => {
      expect(refetchFeatures).toHaveBeenCalledTimes(operation === 'duplicate' ? 1 : 0)
      for (const queryKey of [...appListKeys(), consoleQuery.features.get.queryKey()])
        expect(queryClient.getQueryState(queryKey)?.isInvalidated).toBe(true)
    })
  },
)

async function submitEditMaxActiveRequests(limit: number | null) {
  const user = userEvent.setup()
  service.request.mockResolvedValueOnce(Response.json(app))
  render(<OperationsEntry operation="edit" />)
  await openOperation()
  const input = await screen.findByRole('textbox', { name: 'app.maxActiveRequests' })
  await user.clear(input)
  if (limit !== null) await user.type(input, String(limit))
  await user.click(screen.getByRole('button', { name: /common.operation.save/ }))
  await waitFor(() => {
    if (service.request.mock.calls.length !== 1) throw new Error('Expected save request')
  })
  const request = service.request.mock.calls[0]?.[2]?.request
  expect(request?.method).toBe('PUT')
  return request
}

it.each([0, 12])('submits the number field as a numeric value: %s', async (limit) => {
  const request = await submitEditMaxActiveRequests(limit)
  expect(request).toBeInstanceOf(Request)
  const payload = await request.json()
  expect(payload.max_active_requests).toBe(limit)
})

it('omits max_active_requests when the number field is empty', async () => {
  const request = await submitEditMaxActiveRequests(null)
  expect(request).toBeInstanceOf(Request)
  const payload = await request.json()
  expect(payload).not.toHaveProperty('max_active_requests')
})

it('keeps the shared edit cache policy when closing after a successful save', async () => {
  const user = userEvent.setup()
  const queryClient = createInvalidatingClient()
  const detailKey = consoleQuery.apps.byAppId.get.queryKey({
    input: { params: { app_id: app.id } },
  })
  queryClient.setQueryData(detailKey, app)
  const updated = { ...app, name: 'Saved name' }
  service.request.mockResolvedValueOnce(Response.json(updated))
  renderWithConsoleQuery(<OperationsEntry operation="edit" />, {
    queryClient,
    systemFeatures: { deployment_edition: 'COMMUNITY', rbac_enabled: false },
  })
  await openOperation()
  await user.click(await screen.findByRole('button', { name: /common.operation.save/ }))
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  expect(queryClient.getQueryData(detailKey)).toEqual(updated)
  await waitFor(() =>
    expect(service.emit).toHaveBeenCalledWith(
      'collaboration_event',
      expect.objectContaining({ type: 'app_meta_update' }),
    ),
  )
  for (const queryKey of appListKeys())
    expect(queryClient.getQueryState(queryKey)?.isInvalidated).toBe(true)
})

it('closes the switch dialog and opens the converted app after a successful switch', async () => {
  const user = userEvent.setup()
  service.request.mockResolvedValueOnce(
    Response.json({ new_app_id: 'converted-app', permission_keys: ['app.acl.view_layout'] }),
  )
  renderWithConsoleQuery(<OperationsEntry operation="switchApp" />, {
    queryClient: createConsoleQueryClient(),
    systemFeatures: { deployment_edition: 'COMMUNITY', rbac_enabled: false },
    features: { apps: { size: 1, limit: 10 } },
  })
  await openOperation()
  await user.click(await screen.findByRole('button', { name: 'app.switchStart' }))

  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  expect(navigation.router.push).toHaveBeenCalledWith('/app/converted-app/workflow')
})
