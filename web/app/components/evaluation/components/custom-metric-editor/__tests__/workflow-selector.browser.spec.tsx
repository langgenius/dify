import type { AvailableEvaluationWorkflowResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ComponentProps } from 'react'
import { vi } from 'vite-plus/test'
import { page, userEvent } from 'vite-plus/test/browser'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, pendingResponse, setupFakeApi } from '@/test/fake-api'
import { render } from '@/test/render-with-router'
import WorkflowSelector from '../workflow-selector'

const workflow = (index: number): AvailableEvaluationWorkflowResponse => ({
  app_id: `app-${index}`,
  app_name: `Workflow ${index}`,
  created_at: 0,
  hash: '',
  id: `workflow-${index}`,
  kind: 'standard',
  marked_comment: '',
  marked_name: '',
  type: 'workflow',
  updated_at: 0,
  version: '1',
})

const firstPage = {
  items: Array.from({ length: 20 }, (_, index) => workflow(index + 1)),
  page: 1,
  limit: 20,
  has_more: true,
}
const secondPage = { items: [workflow(21)], page: 2, limit: 20, has_more: false }

const fake = setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
        availableEvaluationWorkflows: {
          get: (input) => (input?.query?.page === 1 ? firstPage : secondPage),
        },
      },
    },
  },
}))

const requestedPages = (keyword?: string) =>
  fake.console.workspaces.current.availableEvaluationWorkflows.get.mock.calls
    .filter(([input]) => input?.query?.keyword === keyword)
    .map(([input]) => input?.query?.page)

const nextFrames = () =>
  new Promise<void>((resolve) =>
    requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
  )

const getTrigger = () =>
  page.getByRole('combobox', { name: 'evaluation.metrics.custom.workflowLabel' })

const getSearchInput = () => page.getByRole('searchbox', { name: 'common.operation.search' })

async function renderSelector(
  props: Partial<ComponentProps<typeof WorkflowSelector>> = {},
  workspacePermissionKeys: string[] = [],
) {
  const onSelect = vi.fn()
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({ workspacePermissionKeys })
  await render(
    <ConsoleProvider>
      <WorkflowSelector value={null} onSelect={onSelect} {...props} />
    </ConsoleProvider>,
  )
  return { onSelect }
}

async function openSelector(
  props: Partial<ComponentProps<typeof WorkflowSelector>> = {},
  workspacePermissionKeys: string[] = [],
) {
  const result = await renderSelector(props, workspacePermissionKeys)
  await getTrigger().click()
  const lastOfFirstPage = page.getByRole('option', { name: 'Workflow 20' })
  await expect.element(lastOfFirstPage).toBeInTheDocument()
  await nextFrames()
  return { ...result, lastOfFirstPage }
}

it('shows the placeholder when nothing is selected and fetches only when opened', async () => {
  await renderSelector()

  await expect
    .element(getTrigger())
    .toHaveTextContent('evaluation.metrics.custom.workflowPlaceholder')
  expect(fake.console.workspaces.current.availableEvaluationWorkflows.get).not.toHaveBeenCalled()
})

it('keeps showing the selected workflow name when it is not on the loaded or filtered page', async () => {
  fake.console.workspaces.current.availableEvaluationWorkflows.get.mockImplementation((input) => ({
    items: input?.query?.keyword ? [workflow(1)] : [workflow(1), workflow(2)],
    page: 1,
    limit: 20,
    has_more: false,
  }))
  await renderSelector({ value: 'app-99', selectedWorkflowName: 'Off-Page Evaluator' })

  await expect.element(getTrigger()).toHaveTextContent('Off-Page Evaluator')
  expect(fake.console.workspaces.current.availableEvaluationWorkflows.get).not.toHaveBeenCalled()

  await getTrigger().click()
  await expect.element(page.getByRole('option', { name: 'Workflow 1' })).toBeVisible()
  await expect.element(getTrigger()).toHaveTextContent('Off-Page Evaluator')

  await getSearchInput().fill('Workflow 1')
  await expect.element(page.getByRole('option', { name: 'Workflow 2' })).not.toBeInTheDocument()
  await expect.element(getTrigger()).toHaveTextContent('Off-Page Evaluator')
})

it('announces initial loading in the status region without showing empty-catalog copy', async () => {
  fake.console.workspaces.current.availableEvaluationWorkflows.get.mockImplementation(() =>
    pendingResponse(),
  )
  await renderSelector({}, ['app.create_and_management'])

  await getTrigger().click()

  await expect.element(page.getByRole('status')).toHaveTextContent('common.loading')
  await expect
    .element(page.getByText('evaluation.metrics.custom.noEvaluationWorkflows'))
    .not.toBeInTheDocument()
  await expect.element(page.getByRole('link')).not.toBeInTheDocument()
})

it('shows an error state and loads workflows after retrying', async () => {
  fake.console.workspaces.current.availableEvaluationWorkflows.get.mockImplementationOnce(() =>
    Promise.reject(apiError({ status: 503, message: 'workflows unavailable' })),
  )
  await renderSelector()

  await getTrigger().click()

  await expect.element(page.getByText('common.dynamicSelect.error')).toBeVisible()
  await page.getByRole('button', { name: 'common.operation.retry' }).click()

  await expect.element(page.getByRole('option', { name: 'Workflow 1', exact: true })).toBeVisible()
  expect(requestedPages()).toEqual([1, 1])
})

it('searches workflows on the server and resets matches when cleared', async () => {
  const serverMatch = { ...workflow(30), app_name: 'Answer Scorer' }
  fake.console.workspaces.current.availableEvaluationWorkflows.get.mockImplementation((input) => ({
    items: input?.query?.keyword ? [workflow(1), serverMatch] : [workflow(1), workflow(2)],
    page: 1,
    limit: 20,
    has_more: false,
  }))
  await renderSelector()

  await getTrigger().click()
  await expect.element(page.getByRole('option', { name: 'Workflow 2' })).toBeVisible()

  await getSearchInput().fill('quality')

  await expect.element(page.getByRole('option', { name: 'Workflow 2' })).not.toBeInTheDocument()
  await expect.element(page.getByRole('option', { name: 'Workflow 1' })).toBeVisible()
  await expect.element(page.getByRole('option', { name: 'Answer Scorer' })).toBeVisible()
  expect(requestedPages('quality')).toEqual([1])

  // SelectClear sits inside the input group as a pointer-only button once a query is present.
  await page.getByRole('dialog').getByRole('button', { includeHidden: true }).click()

  await expect.element(getSearchInput()).toHaveValue('')
  await expect.element(page.getByRole('option', { name: 'Workflow 2' })).toBeVisible()
})

it('marks the selected workflow and selects a workflow on click', async () => {
  fake.console.workspaces.current.availableEvaluationWorkflows.get.mockImplementation(() => ({
    items: [workflow(1), workflow(2)],
    page: 1,
    limit: 20,
    has_more: false,
  }))
  const { onSelect } = await renderSelector({ value: 'app-2', selectedWorkflowName: 'Workflow 2' })

  await getTrigger().click()

  await expect
    .element(page.getByRole('option', { name: 'Workflow 2' }))
    .toHaveAttribute('aria-selected', 'true')
  await expect
    .element(page.getByRole('option', { name: 'Workflow 1' }))
    .toHaveAttribute('aria-selected', 'false')

  await page.getByRole('option', { name: 'Workflow 1' }).click()

  expect(onSelect).toHaveBeenCalledTimes(1)
  expect(onSelect).toHaveBeenCalledWith(workflow(1))
  await expect.element(getTrigger()).toHaveAttribute('aria-expanded', 'false')
})

it('navigates options with arrow keys and selects with Enter while focus stays on the search input', async () => {
  fake.console.workspaces.current.availableEvaluationWorkflows.get.mockImplementation(() => ({
    items: [workflow(1), workflow(2)],
    page: 1,
    limit: 20,
    has_more: false,
  }))
  const { onSelect } = await renderSelector()

  await getTrigger().click()
  await expect.element(page.getByRole('option', { name: 'Workflow 2' })).toBeVisible()
  await expect.element(getSearchInput()).toHaveFocus()

  await userEvent.keyboard('{ArrowDown}')
  await expect
    .element(page.getByRole('option', { name: 'Workflow 1' }))
    .toHaveAttribute('data-highlighted', '')
  await userEvent.keyboard('{ArrowDown}')
  await expect
    .element(page.getByRole('option', { name: 'Workflow 2' }))
    .toHaveAttribute('data-highlighted', '')
  await expect.element(getSearchInput()).toHaveFocus()

  await userEvent.keyboard('{Enter}')

  expect(onSelect).toHaveBeenCalledTimes(1)
  expect(onSelect).toHaveBeenCalledWith(workflow(2))
  await expect.element(getTrigger()).toHaveAttribute('aria-expanded', 'false')
})

it('closes with Escape, returns focus to the trigger, and starts the next search empty', async () => {
  fake.console.workspaces.current.availableEvaluationWorkflows.get.mockImplementation((input) => ({
    items: input?.query?.keyword ? [workflow(1)] : [workflow(1), workflow(2)],
    page: 1,
    limit: 20,
    has_more: false,
  }))
  const { onSelect } = await renderSelector()

  await getTrigger().click()
  await expect.element(page.getByRole('option', { name: 'Workflow 2' })).toBeVisible()
  await getSearchInput().fill('Workflow 1')
  await expect.element(page.getByRole('option', { name: 'Workflow 2' })).not.toBeInTheDocument()

  await userEvent.keyboard('{Escape}')

  await expect.element(page.getByRole('dialog')).not.toBeInTheDocument()
  await expect.element(getTrigger()).toHaveFocus()
  expect(onSelect).not.toHaveBeenCalled()

  await getTrigger().click()
  await expect.element(getSearchInput()).toHaveValue('')
  await expect.element(page.getByRole('option', { name: 'Workflow 2' })).toBeVisible()
})

it('shows no data when a search matches nothing', async () => {
  fake.console.workspaces.current.availableEvaluationWorkflows.get.mockImplementation((input) => ({
    items: input?.query?.keyword ? [] : [workflow(1)],
    page: 1,
    limit: 20,
    has_more: false,
  }))
  await renderSelector({}, ['app.create_and_management'])

  await getTrigger().click()
  await expect.element(page.getByRole('option', { name: 'Workflow 1' })).toBeVisible()
  await getSearchInput().fill('missing')

  await expect.element(page.getByText('common.noData')).toBeVisible()
  await expect
    .element(page.getByText('evaluation.metrics.custom.noEvaluationWorkflows'))
    .not.toBeInTheDocument()
  await expect.element(page.getByRole('link')).not.toBeInTheDocument()
})

it('explains the empty catalog and links to workflow creation when the user can create apps', async () => {
  fake.console.workspaces.current.availableEvaluationWorkflows.get.mockImplementation(() => ({
    items: [],
    page: 1,
    limit: 20,
    has_more: false,
  }))
  await renderSelector({}, ['app.create_and_management'])

  await getTrigger().click()

  await expect
    .element(page.getByText('evaluation.metrics.custom.noEvaluationWorkflows'))
    .toBeVisible()
  await expect
    .element(page.getByRole('link', { name: 'evaluation.metrics.custom.createWorkflow' }))
    .toBeVisible()
})

it('explains the empty catalog without a creation link when the user cannot create apps', async () => {
  fake.console.workspaces.current.availableEvaluationWorkflows.get.mockImplementation(() => ({
    items: [],
    page: 1,
    limit: 20,
    has_more: false,
  }))
  await renderSelector({}, [])

  await getTrigger().click()

  await expect
    .element(page.getByText('evaluation.metrics.custom.noEvaluationWorkflows'))
    .toBeVisible()
  await expect
    .element(page.getByRole('link', { name: 'evaluation.metrics.custom.createWorkflow' }))
    .not.toBeInTheDocument()
})

it('requests the next page only after the list scrolls near its end', async () => {
  const { lastOfFirstPage } = await openSelector()
  expect(requestedPages()).toEqual([1])

  lastOfFirstPage.element().scrollIntoView({ block: 'end' })

  await expect.element(page.getByRole('option', { name: 'Workflow 21' })).toBeInTheDocument()
  expect(requestedPages()).toEqual([1, 2])
})

it('announces the next page loading in a status region until it resolves', async () => {
  const { lastOfFirstPage } = await openSelector()
  const nextPage = hold(fake.console.workspaces.current.availableEvaluationWorkflows.get)

  lastOfFirstPage.element().scrollIntoView({ block: 'end' })

  await nextPage.arrived
  await expect.element(page.getByRole('status')).toHaveTextContent('common.loading')

  nextPage.resolve(secondPage)
  await expect.element(page.getByRole('option', { name: 'Workflow 21' })).toBeInTheDocument()
  await expect.element(page.getByRole('status')).not.toBeInTheDocument()
})

it('does not retry a failed next page while the list stays at its end', async () => {
  fake.console.workspaces.current.availableEvaluationWorkflows.get.mockImplementation((input) =>
    input?.query?.page === 1
      ? firstPage
      : Promise.reject(apiError({ status: 503, message: 'workflows unavailable' })),
  )
  const { lastOfFirstPage } = await openSelector()
  const firstOption = page.getByRole('option', { name: 'Workflow 1', exact: true })

  lastOfFirstPage.element().scrollIntoView({ block: 'end' })
  await expect.poll(() => requestedPages()).toEqual([1, 2])
  await expect.element(page.getByRole('status')).not.toBeInTheDocument()

  firstOption.element().scrollIntoView({ block: 'start' })
  await nextFrames()
  lastOfFirstPage.element().scrollIntoView({ block: 'end' })
  await nextFrames()

  expect(requestedPages()).toEqual([1, 2])
})

it('starts a new search from the top instead of loading pages under the old scroll position', async () => {
  const { lastOfFirstPage } = await openSelector()
  lastOfFirstPage.element().scrollIntoView({ block: 'end' })
  const lastWorkflow = page.getByRole('option', { name: 'Workflow 21' })
  await expect.element(lastWorkflow).toBeInTheDocument()
  lastWorkflow.element().scrollIntoView({ block: 'end' })

  await userEvent.type(getSearchInput(), 'Workflow')

  await expect.poll(() => requestedPages('Workflow')).toEqual([1])
  await expect.element(page.getByRole('option', { name: 'Workflow 1', exact: true })).toBeVisible()
  await nextFrames()
  expect(requestedPages('Workflow')).toEqual([1])
})
