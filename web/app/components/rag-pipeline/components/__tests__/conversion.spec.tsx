import { QueryClient } from '@tanstack/react-query'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { consoleQuery } from '@/service/console'
import { renderWithAccountProfile as renderWithoutRouter } from '@/test/console/account-profile'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import Conversion from '../conversion'

const navigation = createTestNavigation({
  url: '/datasets/ds-123',
  params: { datasetId: 'ds-123' },
})
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

const mockConvert = vi.fn()
const datasetDetailKey = consoleQuery.datasets.byDatasetId.get.queryKey({
  input: { params: { dataset_id: 'ds-123' } },
})
vi.mock('@/context/workspace-state', async () => {
  const { createWorkspaceStateModuleMock } = await import('@/test/console/state-fixture')
  return createWorkspaceStateModuleMock(() => ({
    currentWorkspace: { id: 'workspace-1' },
  }))
})

let mockDatasetDetailState = {
  dataset: {
    permission_keys: ['dataset.acl.edit'],
    maintainer: 'maintainer-id',
  },
}
vi.mock('@/context/dataset-detail', () => ({
  useDatasetDetailContextWithSelector: (
    selector: (state: typeof mockDatasetDetailState) => unknown,
  ) => selector(mockDatasetDetailState),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'rag.pipelines.transform.datasets.byDatasetId.post': (input) => mockConvert(input),
    }),
  }
})

const { mockToast } = vi.hoisted(() => {
  const mockToast = Object.assign(vi.fn(), {
    success: vi.fn(),
    error: vi.fn(),
    warning: vi.fn(),
    info: vi.fn(),
    dismiss: vi.fn(),
    update: vi.fn(),
    promise: vi.fn(),
  })
  return { mockToast }
})

vi.mock('@/app/notifications', () => ({
  toast: mockToast,
}))

vi.mock('../screenshot', () => ({
  default: () => <div data-testid="screenshot" />,
}))

vi.mock('@/context/permission-state', async () => {
  const { createPermissionStateModuleMock } = await import('@/test/console/state-fixture')

  return createPermissionStateModuleMock(() => ({
    workspacePermissionKeys: [],
  }))
})

describe('Conversion', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockConvert.mockReset().mockResolvedValue({ status: 'success' })
    vi.spyOn(QueryClient.prototype, 'invalidateQueries')
    mockDatasetDetailState = {
      dataset: {
        permission_keys: ['dataset.acl.edit'],
        maintainer: 'maintainer-id',
      },
    }
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('should disable convert button when dataset lacks edit ACL', async () => {
    const user = userEvent.setup()
    mockDatasetDetailState = {
      dataset: {
        permission_keys: ['dataset.acl.readonly'],
        maintainer: 'maintainer-id',
      },
    }

    render(<Conversion />)

    const convertButton = screen.getByRole('button', { name: 'datasetPipeline.operations.convert' })
    expect(convertButton).toBeDisabled()

    await user.click(convertButton)

    expect(screen.queryByText('datasetPipeline.conversion.confirm.title')).not.toBeInTheDocument()
    expect(mockConvert).not.toHaveBeenCalled()
  })

  it('should hide confirm modal when cancel is clicked', async () => {
    const user = userEvent.setup()
    render(<Conversion />)

    await user.click(screen.getByRole('button', { name: 'datasetPipeline.operations.convert' }))
    expect(screen.getByText('datasetPipeline.conversion.confirm.title')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'common.operation.cancel' }))
    expect(mockConvert).not.toHaveBeenCalled()
    await waitFor(() => {
      expect(screen.queryByText('datasetPipeline.conversion.confirm.title')).not.toBeInTheDocument()
    })
  })

  it('should handle successful conversion', async () => {
    const user = userEvent.setup()
    mockConvert.mockResolvedValue({ status: 'success' })

    render(<Conversion />)

    await user.click(screen.getByRole('button', { name: 'datasetPipeline.operations.convert' }))
    await user.click(screen.getByRole('button', { name: 'common.operation.confirm' }))

    await waitFor(() =>
      expect(mockToast.success).toHaveBeenCalledWith('datasetPipeline.conversion.successMessage'),
    )
    expect(mockConvert).toHaveBeenCalledExactlyOnceWith({ params: { dataset_id: 'ds-123' } })
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    expect(QueryClient.prototype.invalidateQueries).toHaveBeenCalledWith({
      queryKey: datasetDetailKey,
    })
  })

  it('should handle failed conversion', async () => {
    const user = userEvent.setup()
    mockConvert.mockResolvedValue({ status: 'failed' })

    render(<Conversion />)

    await user.click(screen.getByRole('button', { name: 'datasetPipeline.operations.convert' }))
    await user.click(screen.getByRole('button', { name: 'common.operation.confirm' }))

    await waitFor(() =>
      expect(mockToast.error).toHaveBeenCalledWith('datasetPipeline.conversion.errorMessage'),
    )
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()
    expect(QueryClient.prototype.invalidateQueries).not.toHaveBeenCalled()
  })

  it('should handle conversion error', async () => {
    const user = userEvent.setup()
    mockConvert.mockRejectedValue(new Error('Request failed'))

    render(<Conversion />)

    await user.click(screen.getByRole('button', { name: 'datasetPipeline.operations.convert' }))
    await user.click(screen.getByRole('button', { name: 'common.operation.confirm' }))

    await waitFor(() => expect(mockToast.error).toHaveBeenCalledWith('Request failed'))
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()
    expect(QueryClient.prototype.invalidateQueries).not.toHaveBeenCalled()
  })
})
