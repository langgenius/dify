import type { KnowledgeOption } from '../knowledge-picker'
import { useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { KnowledgePicker } from '../knowledge-picker'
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
const fake = setupFakeApi(() => ({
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

const emptySelection: KnowledgeOption[] = []

function ControlledKnowledgePicker({
  initialSelected = emptySelection,
  busy = false,
  onChange,
}: {
  initialSelected?: KnowledgeOption[]
  busy?: boolean
  onChange?: (items: KnowledgeOption[]) => void
}) {
  const [selected, setSelected] = useState<KnowledgeOption[]>(initialSelected)
  return (
    <KnowledgePicker
      busy={busy}
      selected={selected}
      onChange={(next) => {
        setSelected(next)
        onChange?.(next)
      }}
    />
  )
}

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
    .element(page.getByRole('dialog', { name: 'workflow.nodes.knowledgeRetrieval.knowledge' }))
    .toBeVisible()
  await expect
    .element(page.getByRole('option', { name: /Manual only/ }))
    .toHaveAttribute('aria-disabled', 'true')
  await page.getByRole('button', { name: 'workflow.common.loadMore' }).click()
  await expect.element(page.getByRole('option', { name: /Customer support/ })).toBeVisible()
  const input = page.getByPlaceholder('common.placeholder.search')
  await input.fill('support')
  await expect.element(page.getByRole('option', { name: /Refund policy/ })).not.toBeInTheDocument()
  await page.getByRole('option', { name: /Customer support/ }).click()
  await expect.element(input).toHaveValue('support')
  await userEvent.keyboard('{Escape}')
  await expect.element(trigger.getByText(manual.label, { exact: false })).toBeVisible()
  await expect.element(trigger.getByText(classic.label, { exact: false })).toBeVisible()
  await trigger.click()
  await expect.element(page.getByPlaceholder('common.placeholder.search')).toHaveValue('')
  await page.getByRole('option', { name: /Refund policy/ }).click()
  expect(change).toHaveBeenLastCalledWith('confirm_resources', {
    resource_ids: ['model', manual.id],
    resource_labels: { [manual.id]: manual.label },
  })
})

it('shows loading, empty catalog, empty search, and retries after an error', async () => {
  const { queryClient } = createConsoleQueryWrapper()
  const pending = hold(fake.console.difyBuilder.knowledgeBases.get)

  const screen = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <ControlledKnowledgePicker />
    </QueryClientTestProvider>,
  )

  const trigger = screen.getByRole('combobox', {
    name: 'workflow.nodes.knowledgeRetrieval.knowledge',
  })
  await trigger.click()
  await pending.arrived
  await expect.element(page.getByRole('status')).toHaveTextContent('common.loading')

  pending.resolve({ page: 1, has_more: false, data: [] })
  await expect
    .element(page.getByRole('status'))
    .toHaveTextContent('dataset.firstEmpty.noCreatePermission')

  const input = page.getByPlaceholder('common.placeholder.search')
  await input.fill('missing')
  await expect
    .element(page.getByRole('status'))
    .toHaveTextContent('common.dataSource.notion.selector.noSearchResult')

  fake.use({
    console: {
      difyBuilder: {
        knowledgeBases: {
          get: () => {
            throw apiError({ status: 500, message: 'Server unavailable' })
          },
        },
      },
    },
  })
  await input.fill('retry-me')
  await expect.element(page.getByRole('alert')).toHaveTextContent('common.dynamicSelect.error')
  await expect.element(page.getByRole('status')).not.toBeInTheDocument()

  fake.use({
    console: {
      difyBuilder: {
        knowledgeBases: {
          get: () => ({ page: 1, has_more: false, data: [classic] }),
        },
      },
    },
  })
  await page.getByRole('button', { name: 'common.operation.retry' }).click()
  await expect.element(page.getByRole('option', { name: /Refund policy/ })).toBeVisible()
})

it('enforces the 10-agent knowledge base cap, shows view-only reason, and clears selection', async () => {
  const selectedAgents: KnowledgeOption[] = Array.from({ length: 10 }, (_, index) => ({
    id: `knowledge-fs:agent-${index + 1}`,
    label: `Agent KB ${index + 1}`,
    disabled_reason: null,
  }))
  const extraAgent: KnowledgeOption = {
    id: 'knowledge-fs:agent-11',
    label: 'Agent KB 11',
    disabled_reason: null,
  }
  const viewOnly: KnowledgeOption = {
    id: 'dataset:view-only',
    label: 'Read only KB',
    disabled_reason: 'permission',
  }
  fake.use({
    console: {
      difyBuilder: {
        knowledgeBases: {
          get: () => ({
            page: 1,
            has_more: false,
            data: [...selectedAgents, extraAgent, classic, viewOnly],
          }),
        },
      },
    },
  })

  const { queryClient } = createConsoleQueryWrapper()
  const onChange = vi.fn()
  const screen = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <ControlledKnowledgePicker initialSelected={selectedAgents} onChange={onChange} />
    </QueryClientTestProvider>,
  )

  const trigger = screen.getByRole('combobox', {
    name: 'workflow.nodes.knowledgeRetrieval.knowledge',
  })
  await trigger.click()

  await expect
    .element(page.getByRole('option', { name: /Agent KB 11/ }))
    .toHaveAttribute('aria-disabled', 'true')
  await expect
    .element(page.getByRole('option', { name: /Agent KB 1 / }))
    .not.toHaveAttribute('aria-disabled', 'true')
  await expect
    .element(page.getByRole('option', { name: /Refund policy/ }))
    .not.toHaveAttribute('aria-disabled', 'true')
  await expect
    .element(page.getByRole('option', { name: /Read only KB/ }))
    .toHaveAttribute('aria-disabled', 'true')
  await expect
    .element(page.getByRole('option', { name: /Read only KB/ }))
    .toMatchTextContent('workflow.common.viewOnly')

  // Unselecting one agent KB lifts the 10-agent cap for the 11th option.
  await page.getByRole('option', { name: /Agent KB 1 / }).click()
  await expect
    .element(page.getByRole('option', { name: /Agent KB 11/ }))
    .not.toHaveAttribute('aria-disabled', 'true')

  await page.getByRole('button', { name: 'common.operation.clear' }).click()
  expect(onChange).toHaveBeenLastCalledWith([])
  await expect.element(trigger).toHaveTextContent('common.operation.search')
})
