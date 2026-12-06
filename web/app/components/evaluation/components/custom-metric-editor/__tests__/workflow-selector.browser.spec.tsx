import type { AvailableEvaluationWorkflowResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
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

const fake = setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
        availableEvaluationWorkflows: {
          get: (input) =>
            input?.query?.page === 1
              ? {
                  items: Array.from({ length: 20 }, (_, index) => workflow(index + 1)),
                  page: 1,
                  limit: 20,
                  has_more: true,
                }
              : { items: [workflow(21)], page: 2, limit: 20, has_more: false },
        },
      },
    },
  },
}))

const requestedPages = () =>
  fake.console.workspaces.current.availableEvaluationWorkflows.get.mock.calls.map(
    ([input]) => input?.query?.page,
  )

it('requests the next page only after the list scrolls near its end', async () => {
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({ workspacePermissionKeys: [] })
  await render(
    <ConsoleProvider>
      <WorkflowSelector value={null} onSelect={() => {}} />
    </ConsoleProvider>,
  )
  await page.getByRole('button', { name: 'evaluation.metrics.custom.workflowLabel' }).click()
  const lastOfFirstPage = page.getByRole('option', { name: 'Workflow 20' })
  await expect.element(lastOfFirstPage).toBeInTheDocument()
  await new Promise<void>((resolve) =>
    requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
  )
  expect(requestedPages()).toEqual([1])

  lastOfFirstPage.element().scrollIntoView({ block: 'end' })

  await expect.element(page.getByRole('option', { name: 'Workflow 21' })).toBeInTheDocument()
  expect(requestedPages()).toEqual([1, 2])
})
