import type { KnowledgeOption } from '../knowledge-picker'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { setupFakeApi } from '@/test/fake-api'
import { ResourcePicker } from '../picker'

const classic: KnowledgeOption = {
  id: 'dataset:refund',
  label: 'Refund policy',
  disabled_reason: null,
}
const manual: KnowledgeOption = {
  id: 'knowledge-fs:manual',
  label: 'Customer support',
  disabled_reason: null,
}
const disabled: KnowledgeOption = {
  id: 'knowledge-fs:private',
  label: 'Manual only',
  disabled_reason: 'workflow_disabled',
}
setupFakeApi(() => ({
  console: {
    difyBuilder: {
      knowledgeBases: {
        get: (input) => {
          const query = input?.query
          const q = query?.query ?? ''
          const page = query?.page ?? 1
          const data = q
            ? [manual, disabled, classic].filter((it) =>
                it.label.toLowerCase().includes(q.toLowerCase()),
              )
            : page === 1
              ? [classic, disabled]
              : [manual]
          return { page, has_more: !q && page === 1, data }
        },
      },
    },
  },
}))

it('preselects the recommendation and retains manual choices across search, pagination and reopening', async () => {
  const { queryClient } = createConsoleQueryWrapper()
  const change = vi.fn()
  const screen = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <ResourcePicker
        busy={false}
        onActionPayloadChange={change}
        item={{
          kind: 'resource_select',
          seq: 1,
          at_version: 1,
          payload: {
            recommended: [
              { id: 'model', label: 'Model', kind: 'model', meta: '', readiness: 'ready' },
              {
                id: classic.id,
                label: classic.label,
                kind: 'knowledge',
                meta: '',
                readiness: 'ready',
              },
            ],
          },
        }}
      />
    </QueryClientTestProvider>,
  )
  const trigger = screen.getByRole('combobox', {
    name: 'workflow.nodes.knowledgeRetrieval.knowledge',
  })
  await expect.element(trigger.getByText(classic.label, { exact: false })).toBeVisible()
  await trigger.click()
  await expect
    .element(page.getByRole('option', { name: /Manual only/ }))
    .toHaveAttribute('aria-disabled', 'true')
  await page.getByRole('button', { name: 'workflow.common.loadMore' }).click()
  await expect.element(page.getByRole('option', { name: /Customer support/ })).toBeVisible()
  const input = page.getByPlaceholder('common.placeholder.search')
  await input.fill('support')
  await expect.element(page.getByRole('option', { name: /Refund policy/ })).not.toBeInTheDocument()
  await page.getByRole('option', { name: /Customer support/ }).click()
  await userEvent.keyboard('{Escape}')
  await expect.element(trigger.getByText(manual.label, { exact: false })).toBeVisible()
  await expect.element(trigger.getByText(classic.label, { exact: false })).toBeVisible()
  await trigger.click()
  await page.getByRole('option', { name: /Refund policy/ }).click()
  expect(change).toHaveBeenLastCalledWith('confirm_resources', {
    resource_ids: ['model', manual.id],
    resource_labels: { [manual.id]: manual.label },
  })
})
