import type { NodeOutPutVar } from '@/app/components/workflow/types'
import { QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import { ReactFlowProvider } from 'reactflow'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { BlockEnum, VarType } from '@/app/components/workflow/types'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { consoleQuery } from '@/service/console'
import { createTestQueryClient } from '@/test/query-client'
import PromptEditor from '../index'

const availableVariables: NodeOutPutVar[] = [
  {
    nodeId: 'start',
    title: 'Start',
    vars: [
      { variable: 'i', type: VarType.string },
      { variable: 'j', type: VarType.string },
      { variable: 'k', type: VarType.string },
      { variable: 'query', type: VarType.string },
    ],
  },
]

function VariablePickerEditor() {
  const [queryClient] = useState(() => {
    const client = createTestQueryClient()
    client.setQueryData(consoleQuery.workspaces.current.modelProviders.summary.get.queryKey(), {
      data: [],
      plugins: {},
    })
    return client
  })
  const [value, setValue] = useState('')

  return (
    <QueryClientProvider client={queryClient}>
      <ReactFlowProvider>
        <EventEmitterContextProvider>
          <PromptEditor
            aria-label="Form content"
            batchChanges
            className="min-h-20"
            value={value}
            onChange={setValue}
            workflowVariableBlock={{
              show: true,
              variables: availableVariables,
              workflowNodesMap: { start: { title: 'Start', type: BlockEnum.Start } },
            }}
          />
          <output aria-label="Form value">{value}</output>
        </EventEmitterContextProvider>
      </ReactFlowProvider>
    </QueryClientProvider>
  )
}

async function openBracePicker() {
  await render(<VariablePickerEditor />)
  const editor = page.getByRole('textbox', { name: 'Form content' })
  await editor.click()
  await userEvent.keyboard('{{')
  await expect.element(page.getByText('i', { exact: true })).toBeVisible()
  await expect
    .element(page.getByRole('searchbox', { name: 'workflow.common.searchVar' }))
    .toBeVisible()
  await expect.element(editor).toHaveFocus()
  return editor
}

async function expectFormValue(text: string) {
  const value = page.getByRole('status', { name: 'Form value' })
  await expect.element(value).toBeInTheDocument()
  await expect.poll(() => value.element().textContent).toBe(text)
}

it('keeps variable search focused when a batched prompt change reaches the form', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  const editor = await openBracePicker()
  const search = page.getByRole('searchbox', { name: 'workflow.common.searchVar' })
  await search.click()
  await userEvent.keyboard('qu')
  await expect.element(search).toHaveValue('qu')

  await vi.advanceTimersByTimeAsync(250)
  await expectFormValue('{')
  await expect.element(search).toHaveFocus()
  await userEvent.keyboard('ery')
  await expect.element(search).toHaveValue('query')
  await userEvent.keyboard('{Enter}')

  await vi.advanceTimersByTimeAsync(250)
  await expectFormValue('{{#start.query#}}')
  await expect.element(editor).toHaveFocus()
})
