import type { AvailableEvaluationWorkflowResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { apiError, setupFakeApi } from '@/test/fake-api'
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

const openSelector = async () => {
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({ workspacePermissionKeys: [] })
  await render(
    <ConsoleProvider>
      <WorkflowSelector value={null} onSelect={() => {}} />
    </ConsoleProvider>,
  )
  await page.getByRole('combobox', { name: /^evaluation\.metrics\.custom\.workflowLabel/ }).click()
  const lastOfFirstPage = page.getByRole('option', { name: 'Workflow 20' })
  await expect.element(lastOfFirstPage).toBeInTheDocument()
  await nextFrames()
  return { lastOfFirstPage }
}

it('requests the next page only after the list scrolls near its end', async () => {
  const { lastOfFirstPage } = await openSelector()
  expect(requestedPages()).toEqual([1])
  expect(lastOfFirstPage.element().getBoundingClientRect().height).toBe(32)

  lastOfFirstPage.element().scrollIntoView({ block: 'end' })

  await expect.element(page.getByRole('option', { name: 'Workflow 21' })).toBeInTheDocument()
  expect(requestedPages()).toEqual([1, 2])
})

it('starts a new search from the top instead of loading pages under the old scroll position', async () => {
  const { lastOfFirstPage } = await openSelector()
  lastOfFirstPage.element().scrollIntoView({ block: 'end' })
  const lastWorkflow = page.getByRole('option', { name: 'Workflow 21' })
  await expect.element(lastWorkflow).toBeInTheDocument()
  lastWorkflow.element().scrollIntoView({ block: 'end' })

  await userEvent.type(page.getByRole('combobox', { name: 'common.operation.search' }), 'Workflow')

  await expect.poll(() => requestedPages('Workflow')).toEqual([1])
  await expect.element(page.getByRole('option', { name: 'Workflow 1', exact: true })).toBeVisible()
  await nextFrames()
  expect(requestedPages('Workflow')).toEqual([1])
})

it('announces the next page loading in the status region', async () => {
  const nextPage = createDeferred<typeof secondPage>()
  fake.console.workspaces.current.availableEvaluationWorkflows.get.mockImplementation((input) =>
    input?.query?.page === 1 ? firstPage : nextPage.promise,
  )
  const { lastOfFirstPage } = await openSelector()

  lastOfFirstPage.element().scrollIntoView({ block: 'end' })

  await expect.element(page.getByRole('status').getByText('common.loading')).toBeInTheDocument()
  nextPage.resolve(secondPage)
  await expect.element(page.getByRole('option', { name: 'Workflow 21' })).toBeInTheDocument()
  await expect.element(page.getByText('common.loading')).not.toBeInTheDocument()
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
  await expect.element(page.getByText('common.loading')).not.toBeInTheDocument()

  firstOption.element().scrollIntoView({ block: 'start' })
  await nextFrames()
  lastOfFirstPage.element().scrollIntoView({ block: 'end' })
  await nextFrames()

  expect(requestedPages()).toEqual([1, 2])
})
