import type { ComponentProps } from 'react'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { consoleQuery } from '@/service/console'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import StatusItem from '../index'

const { changeStatus, toastError } = vi.hoisted(() => ({
  changeStatus: vi.fn(),
  toastError: vi.fn(),
}))
vi.mock('@/app/notifications', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/app/notifications')>()),
  toast: { error: toastError },
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'datasets.byDatasetId.documents.status.byAction.batch.patch': changeStatus,
    }),
  }
})
const detail = { enabled: true, archived: false, id: 'doc-1' }
const show = (props: Partial<ComponentProps<typeof StatusItem>> = {}) =>
  render(
    <StatusItem
      status="available"
      scene="detail"
      datasetId="dataset-1"
      detail={detail}
      canEdit
      {...props}
    />,
  )
beforeEach(() => {
  changeStatus.mockResolvedValue({ result: 'success' })
})
afterEach(() => vi.useRealTimers())

it('discloses an indexing error without exposing editing controls in the list', async () => {
  const user = userEvent.setup()
  render(<StatusItem status="error" errorMessage="Parse failed" />)
  expect(screen.queryByRole('switch')).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'datasetDocuments.list.status.error' }))
  expect(await screen.findByRole('dialog')).toHaveTextContent('Parse failed')
})

it.each([
  { status: 'queuing' },
  { status: 'indexing' },
  { status: 'paused' },
  { detail: { ...detail, archived: true } },
  { canEdit: false },
] satisfies Partial<ComponentProps<typeof StatusItem>>[])(
  'prevents status changes for %j',
  async (props) => {
    const user = userEvent.setup()
    show(props)
    const toggle = screen.getByRole('switch')
    expect(toggle).toHaveAttribute('aria-disabled', 'true')
    await user.click(toggle)
    expect(changeStatus).not.toHaveBeenCalled()
  },
)

it.each([
  {
    initialStatus: 'disabled' as const,
    enabled: false,
    action: 'enable',
    expectedLabel: 'datasetDocuments.list.status.available',
  },
  {
    initialStatus: 'available' as const,
    enabled: true,
    action: 'disable',
    expectedLabel: 'datasetDocuments.list.status.disabled',
  },
])(
  'optimistically updates $action on click, deduplicates rapid clicks while pending, and notifies on settle',
  async ({ initialStatus, enabled, action, expectedLabel }) => {
    const user = userEvent.setup()
    let resolveRequest!: (value: { result: 'success' }) => void
    changeStatus.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveRequest = resolve
        }),
    )
    const onUpdate = vi.fn()
    show({
      status: initialStatus,
      detail: { ...detail, enabled },
      onUpdate,
    })
    const toggle = screen.getByRole('switch')
    await user.click(toggle)
    // Immediate optimistic flip & API call while the network request is still in-flight
    expect(changeStatus).toHaveBeenCalledExactlyOnceWith({
      params: { dataset_id: 'dataset-1', action },
      query: { document_id: ['doc-1'] },
    })
    await waitFor(() => {
      expect(toggle).toHaveAttribute('aria-checked', String(!enabled))
      expect(screen.getByText(expectedLabel)).toBeInTheDocument()
    })
    expect(onUpdate).not.toHaveBeenCalled()

    await user.click(toggle)
    expect(changeStatus).toHaveBeenCalledTimes(1)

    resolveRequest({ result: 'success' })
    await waitFor(() => expect(onUpdate).toHaveBeenCalledExactlyOnceWith(action))
  },
)

it('rolls back optimistic switch state and reports failed status changes', async () => {
  const user = userEvent.setup()
  let rejectRequest!: (error: Error) => void
  changeStatus.mockImplementationOnce(
    () =>
      new Promise((_resolve, reject) => {
        rejectRequest = reject
      }),
  )
  const onUpdate = vi.fn()
  show({ status: 'disabled', detail: { ...detail, enabled: false }, onUpdate })
  const toggle = screen.getByRole('switch')

  await user.click(toggle)
  await waitFor(() => {
    expect(toggle).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByText('datasetDocuments.list.status.available')).toBeInTheDocument()
  })

  rejectRequest(new Error('Unavailable'))
  await waitFor(() => expect(toastError).toHaveBeenCalledWith('Unavailable'))
  expect(toggle).toHaveAttribute('aria-checked', 'false')
  expect(screen.getByText('datasetDocuments.list.status.disabled')).toBeInTheDocument()
  expect(onUpdate).not.toHaveBeenCalled()
})

it('lets a newer shared enable supersede an older pending StatusItem disable', async () => {
  const user = userEvent.setup()
  const pendingDisable = createDeferred<{ result: 'success' }>()
  const pendingBatchEnable = createDeferred<{ result: 'success' }>()
  changeStatus
    .mockReturnValueOnce(pendingDisable.promise)
    .mockReturnValueOnce(pendingBatchEnable.promise)

  const { queryClient } = show({
    status: 'available',
    detail: { ...detail, enabled: true },
  })
  const toggle = screen.getByRole('switch')
  expect(toggle).toHaveAttribute('aria-checked', 'true')

  await user.click(toggle)
  await waitFor(() => {
    expect(toggle).toHaveAttribute('aria-checked', 'false')
    expect(screen.getByText('datasetDocuments.list.status.disabled')).toBeInTheDocument()
  })

  await act(async () => {
    void queryClient
      .getMutationCache()
      .build(
        queryClient,
        consoleQuery.datasets.byDatasetId.documents.status.byAction.batch.patch.mutationOptions(),
      )
      .execute({
        params: { dataset_id: 'dataset-1', action: 'enable' },
        query: { document_id: ['doc-1'] },
      })
  })

  await waitFor(() => {
    expect(toggle).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByText('datasetDocuments.list.status.available')).toBeInTheDocument()
  })

  await act(async () => {
    pendingBatchEnable.resolve({ result: 'success' })
  })
  expect(toggle).toHaveAttribute('aria-checked', 'true')
  expect(screen.getByText('datasetDocuments.list.status.available')).toBeInTheDocument()

  await act(async () => {
    pendingDisable.resolve({ result: 'success' })
  })
  expect(toggle).toHaveAttribute('aria-checked', 'true')
  expect(screen.getByText('datasetDocuments.list.status.available')).toBeInTheDocument()
})
