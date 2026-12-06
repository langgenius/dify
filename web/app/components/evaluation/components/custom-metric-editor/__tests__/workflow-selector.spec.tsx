import type { AvailableEvaluationWorkflowResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { vi } from 'vite-plus/test'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import WorkflowSelector from '../workflow-selector'

const { mockWorkflowsHandler } = vi.hoisted(() => ({
  mockWorkflowsHandler: vi.fn(),
}))

// boundary: the available evaluation workflows endpoint answers server-side search and paging.
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.availableEvaluationWorkflows.get': (input: unknown) =>
        mockWorkflowsHandler(input),
    }),
  }
})

const createWorkflow = (appId: string, name: string): AvailableEvaluationWorkflowResponse => ({
  app_id: appId,
  app_name: name,
  created_at: 0,
  hash: '',
  id: `workflow-${appId}`,
  kind: 'standard',
  marked_comment: '',
  marked_name: '',
  type: 'workflow',
  updated_at: 0,
  version: '1',
})

const workflows = [
  createWorkflow('app-1', 'Quality Checker'),
  createWorkflow('app-2', 'Tone Grader'),
]

type WorkflowsInput = { query?: { keyword?: string } }

const answerWithWorkflows = (items: AvailableEvaluationWorkflowResponse[]) => {
  mockWorkflowsHandler.mockImplementation(async ({ query }: WorkflowsInput) => {
    const keyword = query?.keyword?.toLowerCase()
    return {
      items: keyword
        ? items.filter((workflow) => workflow.app_name.toLowerCase().includes(keyword))
        : items,
      page: 1,
      limit: 20,
      has_more: false,
    }
  })
}

const getTrigger = () =>
  screen.getByRole('combobox', { name: /^evaluation\.metrics\.custom\.workflowLabel/ })
const getSearchInput = () => screen.getByRole('combobox', { name: 'common.operation.search' })

const renderSelector = (
  props: Partial<React.ComponentProps<typeof WorkflowSelector>> = {},
  workspacePermissionKeys: string[] = [],
) => {
  const onSelect = vi.fn()
  renderWithConsoleQuery(<WorkflowSelector value={null} onSelect={onSelect} {...props} />, {
    workspacePermissionKeys,
  })
  return { onSelect }
}

describe('WorkflowSelector', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    answerWithWorkflows(workflows)
  })

  it('names the trigger with its purpose and the caller-provided name of an unloaded selection', () => {
    renderSelector({ value: 'app-9', selectedWorkflowName: 'Saved Evaluator' })

    expect(getTrigger()).toHaveAccessibleName(
      'evaluation.metrics.custom.workflowLabel Saved Evaluator',
    )
    expect(mockWorkflowsHandler).not.toHaveBeenCalled()
  })

  it('names the trigger with the placeholder when nothing is selected', () => {
    renderSelector()

    expect(getTrigger()).toHaveAccessibleName(
      'evaluation.metrics.custom.workflowLabel evaluation.metrics.custom.workflowPlaceholder',
    )
  })

  it('announces loading in the status region, not as an empty result', async () => {
    mockWorkflowsHandler.mockImplementation(() => new Promise(() => {}))
    const user = userEvent.setup()
    renderSelector({}, ['app.create_and_management'])

    await user.click(getTrigger())

    const status = await screen.findByText('common.loading')
    expect(status.closest('[role="status"]')).toHaveTextContent('common.loading')
    expect(screen.queryByText('evaluation.metrics.custom.noEvaluationWorkflows')).toBeNull()
    expect(screen.queryByRole('link')).toBeNull()
  })

  it('searches workflows on the server and shows every server match', async () => {
    const serverMatch = createWorkflow('app-3', 'Answer Scorer')
    mockWorkflowsHandler.mockImplementation(async ({ query }: WorkflowsInput) => ({
      items: query?.keyword ? [workflows[0], serverMatch] : workflows,
      page: 1,
      limit: 20,
      has_more: false,
    }))
    const user = userEvent.setup()
    renderSelector()

    await user.click(getTrigger())
    await screen.findByRole('option', { name: 'Tone Grader' })
    await user.type(getSearchInput(), 'quality')

    await waitFor(() => expect(screen.queryByRole('option', { name: 'Tone Grader' })).toBeNull())
    expect(screen.getByRole('option', { name: 'Quality Checker' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'Answer Scorer' })).toBeInTheDocument()
    expect(mockWorkflowsHandler).toHaveBeenLastCalledWith({
      query: expect.objectContaining({ keyword: 'quality' }),
    })
  })

  it('marks the selected workflow', async () => {
    const user = userEvent.setup()
    renderSelector({ value: 'app-2' })

    await user.click(getTrigger())

    expect(await screen.findByRole('option', { name: 'Tone Grader' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    expect(screen.getByRole('option', { name: 'Quality Checker' })).toHaveAttribute(
      'aria-selected',
      'false',
    )
  })

  it('selects a workflow on click and closes the popup', async () => {
    const user = userEvent.setup()
    const { onSelect } = renderSelector()

    await user.click(getTrigger())
    await user.click(await screen.findByRole('option', { name: 'Tone Grader' }))

    expect(onSelect).toHaveBeenCalledWith(workflows[1])
    await waitFor(() => expect(getTrigger()).toHaveAttribute('aria-expanded', 'false'))
  })

  it('selects the highlighted workflow with arrow keys and Enter, then closes', async () => {
    const user = userEvent.setup()
    const { onSelect } = renderSelector()

    await user.click(getTrigger())
    await screen.findByRole('option', { name: 'Tone Grader' })
    expect(getSearchInput()).toHaveFocus()
    await user.keyboard('{ArrowDown}')
    await user.keyboard('{ArrowDown}')
    await user.keyboard('{Enter}')

    expect(onSelect).toHaveBeenCalledTimes(1)
    expect(onSelect).toHaveBeenCalledWith(workflows[1])
    await waitFor(() => expect(getTrigger()).toHaveAttribute('aria-expanded', 'false'))
  })

  it('closes with Escape and starts the next search empty', async () => {
    const user = userEvent.setup()
    const { onSelect } = renderSelector()

    await user.click(getTrigger())
    await screen.findByRole('option', { name: 'Tone Grader' })
    await user.type(getSearchInput(), 'quality')
    await user.keyboard('{Escape}')

    await waitFor(() => expect(getTrigger()).toHaveAttribute('aria-expanded', 'false'))
    expect(onSelect).not.toHaveBeenCalled()

    await user.click(getTrigger())
    expect(getSearchInput()).toHaveValue('')
    expect(await screen.findByRole('option', { name: 'Tone Grader' })).toBeInTheDocument()
  })

  it('says no data when the search matches nothing', async () => {
    const user = userEvent.setup()
    renderSelector({}, ['app.create_and_management'])

    await user.click(getTrigger())
    await screen.findByRole('option', { name: 'Tone Grader' })
    await user.type(getSearchInput(), 'missing')

    expect(await screen.findByText('common.noData')).toBeInTheDocument()
    expect(screen.queryByText('evaluation.metrics.custom.noEvaluationWorkflows')).toBeNull()
    expect(screen.queryByRole('link')).toBeNull()
  })

  it.each([
    { name: 'can create apps', permissionKeys: ['app.create_and_management'], showsLink: true },
    { name: 'cannot create apps', permissionKeys: [], showsLink: false },
  ])(
    'explains the empty workspace and links to creation only when the user $name',
    async ({ permissionKeys, showsLink }) => {
      answerWithWorkflows([])
      const user = userEvent.setup()
      renderSelector({}, permissionKeys)

      await user.click(getTrigger())

      expect(
        await screen.findByText('evaluation.metrics.custom.noEvaluationWorkflows'),
      ).toBeInTheDocument()
      expect(
        screen.queryByRole('link', { name: 'evaluation.metrics.custom.createWorkflow' }) !== null,
      ).toBe(showsLink)
    },
  )
})
