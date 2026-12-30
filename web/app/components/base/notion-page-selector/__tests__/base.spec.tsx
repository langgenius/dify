import type { DatasourceCredentialResponse } from '@dify/contracts/api/console/auth/types.gen'
import type { ComponentProps, ReactElement } from 'react'
import type { DataSourceNotionWorkspace } from '@/models/common'
import { zNotionIntegrateInfoListResponse } from '@dify/contracts/api/console/notion/zod.gen'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { CredentialTypeEnum } from '@/app/components/plugins/plugin-auth/types'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { createDeferred } from '@/test/deferred'
import { createNuqsTestRenderer } from '@/test/nuqs-testing'
import NotionPageSelector from '../base'

vi.mock('@tanstack/react-virtual')

const { fetchPages } = vi.hoisted(() => ({ fetchPages: vi.fn() }))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'notion.preImport.pages.get': fetchPages,
    }),
  }
})

const buildCredential = (
  id: string,
  name: string,
  workspaceName: string,
): DatasourceCredentialResponse => ({
  id,
  name,
  type: CredentialTypeEnum.OAUTH2,
  is_default: false,
  avatar_url: '',
  credential: {
    workspace_icon: '',
    workspace_name: workspaceName,
  },
})

const mockCredentialList: DatasourceCredentialResponse[] = [
  buildCredential('c1', 'Cred 1', 'Workspace 1'),
  buildCredential('c2', 'Cred 2', 'Workspace 2'),
]

const mockNotionWorkspaces: DataSourceNotionWorkspace[] = [
  {
    workspace_id: 'w1',
    workspace_icon: '',
    workspace_name: 'Workspace 1',
    pages: [
      {
        page_id: 'root-1',
        page_name: 'Root 1',
        parent_id: 'root',
        page_icon: null,
        type: 'page',
        is_bound: false,
      },
      {
        page_id: 'child-1',
        page_name: 'Child 1',
        parent_id: 'root-1',
        page_icon: null,
        type: 'page',
        is_bound: false,
      },
      {
        page_id: 'bound-1',
        page_name: 'Bound 1',
        parent_id: 'root',
        page_icon: null,
        type: 'page',
        is_bound: true,
      },
    ],
  },
  {
    workspace_id: 'w2',
    workspace_icon: '',
    workspace_name: 'Workspace 2',
    pages: [
      {
        page_id: 'external-1',
        page_name: 'External 1',
        parent_id: 'root',
        page_icon: null,
        type: 'page',
        is_bound: false,
      },
    ],
  },
]

let seedPages = true
const response = () => ({
  notion_info: mockNotionWorkspaces.map((workspace) => ({
    ...workspace,
    pages: workspace.pages.map((page) => ({
      ...page,
      parent_id: page.parent_id === 'root' ? null : page.parent_id,
    })),
  })),
})
const onUrlUpdate = vi.fn()
const renderWithUrlState = createNuqsTestRenderer(renderWithConsoleQuery, () => ({ onUrlUpdate }))
function render(ui: ReactElement<ComponentProps<typeof NotionPageSelector>>) {
  const queryClient = createConsoleQueryClient()
  if (seedPages)
    queryClient.setQueryData(
      consoleQuery.notion.preImport.pages.get.infiniteKey({
        input: () => ({
          query: {
            credential_id: ui.props.credentialList[0]?.id ?? '',
            ...(ui.props.datasetId && { dataset_id: ui.props.datasetId }),
            page_size: 50,
          },
        }),
        initialPageParam: undefined as string | undefined,
      }),
      {
        pages: [zNotionIntegrateInfoListResponse.parse(response())],
        pageParams: [undefined],
      },
    )
  return renderWithUrlState(ui, { queryClient })
}

describe('NotionPageSelector Base', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    seedPages = true
    fetchPages.mockResolvedValue(response())
  })

  it('should render loading state when pages are being fetched', () => {
    seedPages = false
    fetchPages.mockImplementation(() => new Promise(() => {}))

    render(<NotionPageSelector credentialList={mockCredentialList} onSelect={vi.fn()} />)

    expect(screen.getByTestId('notion-page-selector-loading')).toBeInTheDocument()
  })

  it('shows the connector without requesting pages when no credential exists', () => {
    seedPages = false

    render(<NotionPageSelector credentialList={[]} onSelect={vi.fn()} />)

    expect(
      screen.getByRole('button', { name: 'datasetCreation.stepOne.connect' }),
    ).toBeInTheDocument()
    expect(fetchPages).not.toHaveBeenCalled()
  })

  it.each([undefined, ''])(
    'omits an absent dataset ID when loading pages for a new dataset',
    async (datasetId) => {
      seedPages = false

      render(
        <NotionPageSelector
          credentialList={mockCredentialList}
          onSelect={vi.fn()}
          datasetId={datasetId}
        />,
      )

      expect(await screen.findByText('Root 1')).toBeInTheDocument()
      expect(fetchPages).toHaveBeenCalledWith({ query: { credential_id: 'c1', page_size: 50 } })
    },
  )

  it('fetches subsequent pages with start_cursor and merges workspaces across batches', async () => {
    seedPages = false
    fetchPages
      .mockResolvedValueOnce({
        notion_info: [
          {
            workspace_id: 'w1',
            workspace_icon: '',
            workspace_name: 'Workspace 1',
            pages: [
              {
                page_id: 'root-1',
                page_name: 'Root 1',
                parent_id: null,
                page_icon: null,
                type: 'page',
                is_bound: false,
              },
            ],
          },
        ],
        next_cursor: 'cursor-2',
      })
      .mockResolvedValueOnce({
        notion_info: [
          {
            workspace_id: 'w1',
            workspace_icon: '',
            workspace_name: 'Workspace 1',
            pages: [
              {
                page_id: 'root-2',
                page_name: 'Root 2',
                parent_id: null,
                page_icon: null,
                type: 'page',
                is_bound: false,
              },
            ],
          },
        ],
        next_cursor: null,
      })

    render(
      <NotionPageSelector
        credentialList={mockCredentialList}
        onSelect={vi.fn()}
        datasetId="dataset-1"
      />,
    )

    expect(await screen.findByText('Root 1')).toBeInTheDocument()
    expect(await screen.findByText('Root 2')).toBeInTheDocument()
    expect(fetchPages).toHaveBeenNthCalledWith(1, {
      query: { credential_id: 'c1', dataset_id: 'dataset-1', page_size: 50 },
    })
    expect(fetchPages).toHaveBeenNthCalledWith(2, {
      query: {
        credential_id: 'c1',
        dataset_id: 'dataset-1',
        page_size: 50,
        start_cursor: 'cursor-2',
      },
    })
  })

  it('shows a retryable error instead of a connector when page loading fails', async () => {
    seedPages = false
    fetchPages.mockRejectedValueOnce(new Error('Notion unavailable'))

    const user = userEvent.setup()
    render(<NotionPageSelector credentialList={mockCredentialList} onSelect={vi.fn()} />)

    expect(await screen.findByRole('alert')).toHaveTextContent('common.api.actionFailed')
    expect(
      screen.queryByRole('button', { name: 'datasetCreation.stepOne.connect' }),
    ).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))

    expect(await screen.findByText('Root 1')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it.each(['succeeds', 'fails'])(
    'keeps the page tree as it is when a background refresh %s',
    async (outcome) => {
      const user = userEvent.setup()
      const { queryClient } = render(
        <NotionPageSelector credentialList={mockCredentialList} onSelect={vi.fn()} />,
      )
      await user.click(screen.getAllByRole('button', { name: 'Root 1' })[0]!)
      expect(await screen.findByText('Child 1')).toBeInTheDocument()

      const refresh = createDeferred<ReturnType<typeof response>>()
      fetchPages.mockReturnValueOnce(refresh.promise)
      const pages = { queryKey: consoleQuery.notion.preImport.pages.get.key({ type: 'infinite' }) }
      act(() => void queryClient.refetchQueries(pages))
      await waitFor(() => expect(queryClient.isFetching(pages)).toBe(1))
      expect(screen.getByText('Child 1')).toBeInTheDocument()

      await act(async () => {
        if (outcome === 'fails') refresh.reject(new Error('Notion unavailable'))
        else refresh.resolve(response())
      })
      await waitFor(() => expect(queryClient.isFetching(pages)).toBe(0))
      expect(screen.getByText('Child 1')).toBeInTheDocument()
    },
  )

  it('should render page selector and allow selecting a page tree', async () => {
    const handleSelect = vi.fn()
    const user = userEvent.setup()
    render(<NotionPageSelector credentialList={mockCredentialList} onSelect={handleSelect} />)

    expect(screen.getByText('Root 1')).toBeInTheDocument()
    expect(screen.getByText('External 1')).toBeInTheDocument()
    const checkbox = screen.getByRole('checkbox', { name: 'Root 1' })
    await user.click(checkbox)

    expect(handleSelect).toHaveBeenLastCalledWith(
      expect.arrayContaining([
        expect.objectContaining({ page_id: 'root-1', workspace_id: 'w1' }),
        expect.objectContaining({ page_id: 'child-1', workspace_id: 'w1' }),
        expect.objectContaining({ page_id: 'bound-1', workspace_id: 'w1' }),
      ]),
    )
  })

  it('should keep bound pages disabled and selected by default', async () => {
    const handleSelect = vi.fn()
    const user = userEvent.setup()
    render(<NotionPageSelector credentialList={mockCredentialList} onSelect={handleSelect} />)

    const boundCheckbox = screen.getByRole('checkbox', { name: 'Bound 1' })
    expect(boundCheckbox).toHaveAttribute('aria-checked', 'true')
    await user.click(boundCheckbox)
    expect(handleSelect).not.toHaveBeenCalled()
  })

  it('should filter and clear search results from search input actions', async () => {
    const user = userEvent.setup()
    render(<NotionPageSelector credentialList={mockCredentialList} onSelect={vi.fn()} />)

    const searchName = 'common.dataSource.notion.selector.searchPages'
    const searchInput = screen.getByRole('textbox', { name: searchName })
    await user.type(searchInput, 'no-such-page')
    expect(screen.getByRole('textbox', { name: searchName })).toHaveValue('no-such-page')
    expect(screen.getByText('common.dataSource.notion.selector.noSearchResult')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'common.operation.clear' }))
    expect(screen.getByRole('textbox', { name: searchName })).toHaveValue('')
    expect(screen.getByText('Root 1')).toBeInTheDocument()
  })

  it('should switch credential and reset selection when choosing a different workspace', async () => {
    const handleSelect = vi.fn()
    const onSelectCredential = vi.fn()
    const user = userEvent.setup()
    render(
      <NotionPageSelector
        credentialList={mockCredentialList}
        onSelect={handleSelect}
        onSelectCredential={onSelectCredential}
        datasetId="dataset-1"
      />,
    )

    const selectorBtn = screen.getByRole('combobox', { name: /Workspace 1/ })
    await user.click(selectorBtn)
    const item2 = screen.getByRole('option', { name: /Workspace 2/ })
    await user.click(item2)

    await waitFor(() =>
      expect(fetchPages).toHaveBeenCalledWith({
        query: { dataset_id: 'dataset-1', credential_id: 'c2', page_size: 50 },
      }),
    )
    expect(handleSelect).toHaveBeenCalledWith([])
    expect(onSelectCredential).toHaveBeenLastCalledWith('c2')
  })

  it('should open settings when configuration action in header is clicked', async () => {
    const user = userEvent.setup()
    render(<NotionPageSelector credentialList={mockCredentialList} onSelect={vi.fn()} />)

    await user.click(
      screen.getByRole('button', { name: 'common.dataSource.notion.selector.configure' }),
    )
    await waitFor(() =>
      expect(onUrlUpdate.mock.lastCall?.[0].searchParams.get('settings')).toBe('data-source'),
    )
  })

  it('should preview a page and call onPreview when callback is provided', async () => {
    const onPreview = vi.fn()
    const user = userEvent.setup()
    render(
      <NotionPageSelector
        credentialList={mockCredentialList}
        onSelect={vi.fn()}
        onPreview={onPreview}
        previewPageId="root-1"
      />,
    )

    const previewBtn = screen.getByTestId('notion-page-preview-root-1')
    await user.click(previewBtn)
    expect(onPreview).toHaveBeenCalledWith(
      expect.objectContaining({ page_id: 'root-1', workspace_id: 'w1' }),
    )
  })

  it('should fallback to first credential when current credential is removed in error mode', async () => {
    seedPages = false
    fetchPages.mockRejectedValue(new Error('Notion unavailable'))
    const onSelect = vi.fn()
    const onSelectCredential = vi.fn()
    const { rerender } = render(
      <NotionPageSelector
        credentialList={mockCredentialList}
        onSelect={onSelect}
        onSelectCredential={onSelectCredential}
        datasetId="dataset-fallback"
      />,
    )

    rerender(
      <NotionPageSelector
        credentialList={[buildCredential('c3', 'Cred 3', 'Workspace 3')]}
        onSelect={onSelect}
        onSelectCredential={onSelectCredential}
        datasetId="dataset-fallback"
      />,
    )

    await waitFor(() => {
      expect(fetchPages).toHaveBeenCalledWith({
        query: { dataset_id: 'dataset-fallback', credential_id: 'c3', page_size: 50 },
      })
      expect(onSelect).toHaveBeenCalledWith([])
      expect(onSelectCredential).toHaveBeenLastCalledWith('c3')
    })
  })

  it('should update selected page state when controlled value changes', () => {
    const { rerender } = render(
      <NotionPageSelector
        credentialList={mockCredentialList}
        onSelect={vi.fn()}
        value={['root-1']}
      />,
    )
    expect(screen.getByRole('checkbox', { name: 'Root 1' })).toHaveAttribute('aria-checked', 'true')

    rerender(
      <NotionPageSelector credentialList={mockCredentialList} onSelect={vi.fn()} value={[]} />,
    )
    expect(screen.getByRole('checkbox', { name: 'Root 1' })).toHaveAttribute(
      'aria-checked',
      'false',
    )
  })

  it('should hide preview actions when canPreview is false', () => {
    render(
      <NotionPageSelector
        credentialList={mockCredentialList}
        onSelect={vi.fn()}
        canPreview={false}
      />,
    )
    expect(screen.queryByTestId('notion-page-preview-root-1')).not.toBeInTheDocument()
  })
})
