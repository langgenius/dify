import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { consoleQuery } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/render'
import { createDeferred } from '@/test/deferred'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import EmptyDatasetCreationContent from '../index'

const navigation = createTestNavigation()
const renderWithConsoleQuery = createRouterTestRenderer(
  renderWithConsoleQueryWithoutRouter,
  navigation,
)

const { mockNotify, mockToast } = vi.hoisted(() => {
  const mockNotify = vi.fn()
  const mockToast = Object.assign(mockNotify, {
    success: vi.fn((message, options) => mockNotify({ type: 'success', message, ...options })),
    error: vi.fn((message, options) => mockNotify({ type: 'error', message, ...options })),
    warning: vi.fn((message, options) => mockNotify({ type: 'warning', message, ...options })),
    info: vi.fn((message, options) => mockNotify({ type: 'info', message, ...options })),
    dismiss: vi.fn(),
    update: vi.fn(),
    promise: vi.fn(),
  })
  return { mockNotify, mockToast }
})

vi.mock('@/app/notifications', () => ({
  toast: mockToast,
}))

const mockCreate = vi.hoisted(() =>
  vi.fn<typeof import('@/service/console').consoleClient.datasets.post>(),
)
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'datasets.post': mockCreate,
    }),
  }
})

const dataset = createDatasetFixture({ id: 'created-dataset', name: 'New Dataset' })
const listKey = consoleQuery.datasets.get.queryKey({ input: { query: { page: 1, limit: 20 } } })
const field = () => screen.getByRole('textbox', { name: 'datasetCreation.stepOne.modal.input' })
const confirm = () =>
  screen.getByRole('button', { name: 'datasetCreation.stepOne.modal.confirmButton' })
function setup() {
  const onHide = vi.fn()
  const queryClient = createConsoleQueryClient()
  queryClient.setQueryData(listKey, { data: [], page: 1, limit: 20, total: 0, has_more: false })
  return {
    onHide,
    ...renderWithConsoleQuery(
      <Dialog
        defaultOpen
        onOpenChange={(open) => {
          if (!open) onHide()
        }}
      >
        <DialogContent>
          <EmptyDatasetCreationContent onCreated={onHide} onPendingChange={vi.fn()} />
        </DialogContent>
      </Dialog>,
      { queryClient },
    ),
  }
}
beforeEach(() => mockCreate.mockReset().mockResolvedValue(dataset))

it.each(['', 'A'.repeat(41)])('rejects invalid name length %s before submitting', async (name) => {
  const user = userEvent.setup()
  const { onHide, queryClient } = setup()
  if (name) await user.type(field(), name)
  await user.click(confirm())
  expect(mockNotify).toHaveBeenCalledWith({
    type: 'error',
    message: `datasetCreation.stepOne.modal.${name ? 'nameLengthInvalid' : 'nameNotEmpty'}`,
  })
  expect(mockCreate).not.toHaveBeenCalled()
  expect(onHide).not.toHaveBeenCalled()
  expect(navigation.router.push).not.toHaveBeenCalled()
  expect(queryClient.getQueryState(listKey)?.isInvalidated).toBe(false)
})

it('creates a name at the length limit, invalidates the list and opens its documents', async () => {
  const user = userEvent.setup()
  const { onHide, queryClient } = setup()
  const name = 'A'.repeat(40)
  await user.type(field(), name)
  await user.click(confirm())
  await waitFor(() => expect(onHide).toHaveBeenCalledOnce())
  expect(mockCreate).toHaveBeenCalledExactlyOnceWith({ body: { name } })
  expect(queryClient.getQueryState(listKey)?.isInvalidated).toBe(true)
  expect(navigation.router.push).toHaveBeenCalledExactlyOnceWith(
    '/datasets/created-dataset/documents',
  )
})

it('submits with Enter and prevents duplicate requests until creation completes', async () => {
  const user = userEvent.setup()
  const pending = createDeferred<typeof dataset>()
  mockCreate.mockReturnValueOnce(pending.promise)
  const { onHide } = setup()
  await user.type(field(), 'New Dataset{Enter}')
  await user.keyboard('{Enter}')
  await user.click(confirm())
  expect(mockCreate).toHaveBeenCalledExactlyOnceWith({ body: { name: 'New Dataset' } })
  expect(onHide).not.toHaveBeenCalled()
  await act(async () => pending.resolve(dataset))
  await waitFor(() => expect(onHide).toHaveBeenCalledOnce())
})

it('keeps a failed draft available for retry without navigating or invalidating the list', async () => {
  const user = userEvent.setup()
  mockCreate.mockRejectedValueOnce(new Error('offline'))
  const { onHide, queryClient } = setup()
  await user.type(field(), 'Retry me')
  await user.click(confirm())
  await waitFor(() =>
    expect(mockNotify).toHaveBeenCalledWith({
      type: 'error',
      message: 'datasetCreation.stepOne.modal.failed',
    }),
  )
  expect(field()).toHaveValue('Retry me')
  expect(onHide).not.toHaveBeenCalled()
  expect(navigation.router.push).not.toHaveBeenCalled()
  expect(queryClient.getQueryState(listKey)?.isInvalidated).toBe(false)
  await user.click(confirm())
  await waitFor(() => expect(onHide).toHaveBeenCalledOnce())
  expect(mockCreate).toHaveBeenCalledTimes(2)
})

it('shows the translated message for a duplicate name instead of the server text', async () => {
  const user = userEvent.setup()
  mockCreate.mockRejectedValueOnce(
    createHttpError(new Response(null, { status: 409 }), {
      code: 'dataset_name_duplicate',
      message: 'The dataset name already exists. Please modify your dataset name.',
    }),
  )
  setup()
  await user.type(field(), 'Taken')
  await user.click(confirm())
  await waitFor(() =>
    expect(mockNotify).toHaveBeenCalledWith({
      type: 'error',
      message: 'requestErrors.code.dataset_name_duplicate',
    }),
  )
})

it.each(['datasetCreation.stepOne.modal.cancelButton', 'common.operation.close'])(
  'closes through %s without creating a dataset',
  async (name) => {
    const user = userEvent.setup()
    const { onHide } = setup()
    await user.type(field(), 'Draft')
    await user.click(screen.getByRole('button', { name }))
    expect(onHide).toHaveBeenCalledOnce()
    expect(mockCreate).not.toHaveBeenCalled()
  },
)
