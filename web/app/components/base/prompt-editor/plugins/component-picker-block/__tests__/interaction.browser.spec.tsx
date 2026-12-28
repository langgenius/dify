import type {
  AgentOutputBlockType,
  ContextBlockType,
  QueryBlockType,
  WorkflowVariableBlockType,
} from '../../../types'
import type { NodeOutPutVar, Var } from '@/app/components/workflow/types'
import { QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import { ReactFlowProvider } from 'reactflow'
import { page, server, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { BlockEnum, VarType } from '@/app/components/workflow/types'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createTestQueryClient } from '@/test/query-client'
import PromptEditor from '../../../index'

const defaultVars: NodeOutPutVar[] = [
  {
    nodeId: 'start',
    title: 'Start',
    vars: [
      { variable: 'alpha', type: VarType.string },
      { variable: 'beta', type: VarType.number },
      {
        variable: 'payload',
        type: VarType.object,
        children: [
          { variable: 'allowedField', type: VarType.string },
          { variable: 'blockedField', type: VarType.number },
        ],
      },
    ],
  },
]

const DEFAULT_WORKFLOW_VARIABLE_BLOCK: WorkflowVariableBlockType = {
  show: true,
  variables: defaultVars,
  workflowNodesMap: { start: { title: 'Start', type: BlockEnum.Start } },
}

function PickerEditorHarness({
  initialValue = '',
  workflowVariableBlock = DEFAULT_WORKFLOW_VARIABLE_BLOCK,
  contextBlock,
  queryBlock,
  agentOutputBlock,
}: {
  initialValue?: string
  workflowVariableBlock?: WorkflowVariableBlockType
  contextBlock?: ContextBlockType
  queryBlock?: QueryBlockType
  agentOutputBlock?: AgentOutputBlockType
}) {
  const [queryClient] = useState(() => {
    const client = createTestQueryClient()
    seedModelProviderQueries(client)
    return client
  })
  const [value, setValue] = useState(initialValue)

  return (
    <QueryClientProvider client={queryClient}>
      <ReactFlowProvider>
        <EventEmitterContextProvider>
          <div className="p-6">
            <button type="button">Before editor</button>
            <PromptEditor
              aria-label="Prompt editor"
              className="min-h-24"
              value={value}
              onChange={setValue}
              workflowVariableBlock={workflowVariableBlock}
              contextBlock={contextBlock}
              queryBlock={queryBlock}
              agentOutputBlock={agentOutputBlock}
            />
            <button type="button">Next action</button>
            <output aria-label="Editor value">{value}</output>
          </div>
        </EventEmitterContextProvider>
      </ReactFlowProvider>
    </QueryClientProvider>
  )
}

const editor = () => page.getByRole('textbox', { name: 'Prompt editor' })
const pickerMenu = () => page.getByRole('listbox', { name: 'Typeahead menu', exact: true })
const valueOutput = () => page.getByRole('status', { name: 'Editor value' })

async function expectValue(expected: string) {
  await expect.element(valueOutput()).toBeInTheDocument()
  await expect.poll(() => valueOutput().element().textContent).toBe(expected)
}

it('unifies slash and brace into one inline type-to-filter popup without an inner search input', async () => {
  await page.viewport(800, 600)
  await render(<PickerEditorHarness />)

  await editor().click()
  await userEvent.keyboard('/be')
  await expect.element(pickerMenu()).toBeVisible()
  await expect.element(pickerMenu().getByRole('searchbox')).not.toBeInTheDocument()
  await expect.element(pickerMenu().getByRole('option', { name: /beta/ })).toBeVisible()
  await expect.element(pickerMenu().getByRole('option', { name: /alpha/ })).not.toBeInTheDocument()
  await expect.element(editor()).toHaveFocus()

  // Typing `{` right after `/` switches to the closer trigger with only one listbox open.
  await userEvent.keyboard('{Backspace}{Backspace}{{al')
  await expect.poll(() => document.querySelectorAll('[role="listbox"]').length).toBe(1)
  await expect.element(pickerMenu().getByRole('option', { name: /alpha/ })).toBeVisible()
  await expect.element(pickerMenu().getByRole('option', { name: /beta/ })).not.toBeInTheDocument()

  // URLs and paths do not trigger slash commands.
  await userEvent.keyboard('{Escape}')
  await expect.element(pickerMenu()).not.toBeInTheDocument()
  await userEvent.keyboard('{Backspace}{Backspace}{Backspace}{Backspace}https://example.com/path')
  await expect.element(pickerMenu()).not.toBeInTheDocument()
})

it('inserts workflow variables via mouse click, Enter, and Tab while keeping editor focus', async () => {
  await page.viewport(800, 600)
  await render(<PickerEditorHarness />)

  // Mouse click selection
  await editor().click()
  await userEvent.keyboard('/')
  const betaOption = pickerMenu().getByRole('option', { name: /beta/ })
  await expect.element(betaOption).toBeVisible()
  await betaOption.click()
  await expect.element(pickerMenu()).not.toBeInTheDocument()
  await expect.element(editor()).toHaveFocus()
  await expectValue('{{#start.beta#}}')

  // Enter selection after inline filtering (slash requires a preceding whitespace boundary)
  await userEvent.keyboard(' /al')
  await expect.element(pickerMenu().getByRole('option', { name: /alpha/ })).toBeVisible()
  await userEvent.keyboard('{Enter}')
  await expect.element(pickerMenu()).not.toBeInTheDocument()
  await expect.element(editor()).toHaveFocus()
  await expectValue('{{#start.beta#}} {{#start.alpha#}}')

  // Tab selection on active option (brace works directly adjacent to another chip)
  await userEvent.keyboard('{{be')
  await expect.element(pickerMenu().getByRole('option', { name: /beta/ })).toBeVisible()
  await userEvent.keyboard('{Tab}')
  await expect.element(pickerMenu()).not.toBeInTheDocument()
  await expect.element(editor()).toHaveFocus()
  await expectValue('{{#start.beta#}} {{#start.alpha#}}{{#start.beta#}}')
})

it('navigates across workflow variables and prompt options, skips disabled items, and syncs WCAG ARIA', async () => {
  await page.viewport(800, 600)
  await render(
    <PickerEditorHarness
      contextBlock={{ show: true, selectable: false }}
      queryBlock={{ show: true, selectable: true }}
    />,
  )

  await editor().click()
  await userEvent.keyboard('/')
  await expect.element(pickerMenu()).toBeVisible()

  const alphaOption = pickerMenu().getByRole('option', { name: /alpha/ })
  const betaOption = pickerMenu().getByRole('option', { name: /beta/ })
  const payloadOption = pickerMenu().getByRole('option', { name: /payload/ })
  const queryOption = pickerMenu().getByRole('option', {
    name: 'common.promptEditor.query.item.title',
  })

  // Declarative aria-haspopup, aria-controls, and aria-activedescendant stay synchronized.
  await expect.element(alphaOption).toHaveAttribute('aria-selected', 'true')
  const listboxId = pickerMenu().element().id
  await expect.element(editor()).toHaveAttribute('aria-haspopup', 'listbox')
  await expect.element(editor()).toHaveAttribute('aria-controls', listboxId)
  await expect.element(editor()).toHaveAttribute('aria-activedescendant', alphaOption.element().id)

  // ArrowDown moves alpha -> beta -> payload -> skips disabled Context -> Query.
  await userEvent.keyboard('{ArrowDown}')
  await expect.element(betaOption).toHaveAttribute('aria-selected', 'true')
  await expect.element(editor()).toHaveAttribute('aria-activedescendant', betaOption.element().id)

  // Modifier chords (Shift+ArrowDown, and platform start-of-doc jump) are not hijacked by the menu.
  await userEvent.keyboard('{Shift>}{ArrowDown}{/Shift}')
  await expect.element(betaOption).toHaveAttribute('aria-selected', 'true')
  const jumpToDocStart =
    server.platform === 'darwin' ? '{Meta>}{ArrowUp}{/Meta}' : '{Control>}{Home}{/Control}'
  await userEvent.keyboard(jumpToDocStart)
  await expect.element(pickerMenu()).not.toBeInTheDocument()

  // Return to the end of `/` to continue keyboard traversal across groups.
  await userEvent.keyboard('{ArrowRight}')
  await expect.element(alphaOption).toHaveAttribute('aria-selected', 'true')
  await userEvent.keyboard('{ArrowDown}')
  await expect.element(betaOption).toHaveAttribute('aria-selected', 'true')

  await userEvent.keyboard('{ArrowDown}')
  await expect.element(payloadOption).toHaveAttribute('aria-selected', 'true')

  await userEvent.keyboard('{ArrowDown}')
  await expect.element(queryOption).toHaveAttribute('aria-selected', 'true')
  await expect.element(editor()).toHaveAttribute('aria-activedescendant', queryOption.element().id)

  // End/Home jump directly between last and first enabled options.
  await userEvent.keyboard('{Home}')
  await expect.element(alphaOption).toHaveAttribute('aria-selected', 'true')
  await userEvent.keyboard('{End}')
  await expect.element(queryOption).toHaveAttribute('aria-selected', 'true')

  // Enter inserts Query block and clears aria-haspopup / aria-controls / aria-activedescendant.
  await userEvent.keyboard('{Enter}')
  await expect.element(pickerMenu()).not.toBeInTheDocument()
  await expect.element(editor()).not.toHaveAttribute('aria-haspopup')
  await expect.element(editor()).not.toHaveAttribute('aria-controls')
  await expect.element(editor()).not.toHaveAttribute('aria-activedescendant')
  await expectValue('{{#query#}}')
})

it('supports full keyboard and pointer interaction with nested object fields and filterVar guards', async () => {
  await page.viewport(960, 640)
  const filterVar = (variable: Var) => variable.type === VarType.string
  await render(
    <PickerEditorHarness
      workflowVariableBlock={{
        show: true,
        variables: defaultVars,
        workflowNodesMap: { start: { title: 'Start', type: BlockEnum.Start } },
        filterVar,
      }}
    />,
  )

  await editor().click()
  await userEvent.keyboard('/pay')
  const payloadOption = pickerMenu().getByRole('option', { name: /payload/ })
  await expect.element(payloadOption).toBeVisible()

  // Parent object rejected by filterVar opens its child panel on ArrowRight (or Enter),
  // routes aria-controls / aria-activedescendant to the child listbox, and closes on ArrowLeft.
  await userEvent.keyboard('{ArrowRight}')
  const allowedOption = page.getByRole('option', { name: /allowedField/ })
  const blockedOption = page.getByRole('option', { name: /blockedField/ })
  await expect.element(allowedOption).toBeVisible()
  await expect.element(blockedOption).toBeVisible()
  await expect.element(allowedOption).toHaveAttribute('aria-selected', 'true')
  await expect.element(blockedOption).toHaveAttribute('aria-disabled', 'true')
  const childListbox = allowedOption.element().closest('[role="listbox"]') as HTMLElement
  expect(childListbox).not.toBeNull()
  await expect.element(editor()).toHaveAttribute('aria-controls', childListbox.id)
  await expect
    .element(editor())
    .toHaveAttribute('aria-activedescendant', allowedOption.element().id)

  await userEvent.keyboard('{ArrowLeft}')
  await expect.element(allowedOption).not.toBeInTheDocument()
  await expect.element(payloadOption).toHaveAttribute('aria-selected', 'true')
  await expect.element(editor()).toHaveAttribute('aria-controls', pickerMenu().element().id)

  // Hovering opens the child panel via the single submenu owner: ArrowLeft closes it cleanly even
  // while hovered, filterVar-rejected children remain disabled, and Escape dismisses both layers.
  await payloadOption.hover()
  await expect.element(blockedOption).toBeVisible()
  await userEvent.keyboard('{ArrowLeft}')
  await expect.element(blockedOption).not.toBeInTheDocument()

  await payloadOption.unhover()
  await payloadOption.hover()
  await expect.element(blockedOption).toBeVisible()
  await expect.element(blockedOption).toBeDisabled()
  await userEvent.keyboard('{Escape}')
  await expect.element(pickerMenu()).not.toBeInTheDocument()
  await expect.element(blockedOption).not.toBeInTheDocument()
  await expect.element(editor()).toHaveFocus()
  await expectValue('/pay')

  // Re-open with Backspace + y, expand with Enter, and insert allowed child with Enter.
  await userEvent.keyboard('{Backspace}y')
  await expect.element(payloadOption).toBeVisible()
  await userEvent.keyboard('{Enter}')
  await expect.element(allowedOption).toBeVisible()
  await userEvent.keyboard('{Enter}')
  await expect.element(pickerMenu()).not.toBeInTheDocument()
  await expectValue('{{#start.payload.allowedField#}}')
  await expect.element(editor()).toHaveFocus()
})

it('highlights a non-first option on direct pointer hover and reaches footer actions and Shift+Tab cleanly', async () => {
  await page.viewport(800, 600)
  const onManageInputField = vi.fn()
  await render(
    <PickerEditorHarness
      workflowVariableBlock={{
        ...DEFAULT_WORKFLOW_VARIABLE_BLOCK,
        showManageInputField: true,
        onManageInputField,
      }}
      agentOutputBlock={{ show: true, outputs: [] }}
    />,
  )

  // Direct pointer hover from the editor onto a non-first row activates it for Enter.
  await editor().click()
  await userEvent.keyboard('/')
  const betaOption = pickerMenu().getByRole('option', { name: /beta/ })
  await expect.element(betaOption).toBeVisible()
  await betaOption.hover()
  await expect.element(betaOption).toHaveAttribute('aria-selected', 'true')
  await userEvent.keyboard('{Enter}')
  await expectValue('{{#start.beta#}}')

  // Footer actions (New output + Manage input field) are navigable listbox options reachable via End + Enter.
  await userEvent.keyboard(' /')
  const newOutputOption = pickerMenu().getByRole('option', {
    name: /workflowAgent\.nodes\.agent\.outputVars\.newOutput/,
  })
  const manageOption = pickerMenu().getByRole('option', {
    name: /pipeline\.inputField\.create/,
  })
  await expect.element(newOutputOption).toBeVisible()
  await expect.element(manageOption).toBeVisible()

  await userEvent.keyboard('{End}')
  await expect.element(manageOption).toHaveAttribute('aria-selected', 'true')
  await userEvent.keyboard('{Enter}')
  expect(onManageInputField).toHaveBeenCalledTimes(1)
  await expect.element(pickerMenu()).not.toBeInTheDocument()

  // Shift+Tab dismisses the menu and moves focus backward instead of inserting the active option.
  await editor().click()
  await userEvent.keyboard(' /')
  await expect.element(pickerMenu()).toBeVisible()
  await userEvent.keyboard('{Shift>}{Tab}{/Shift}')
  await expect.element(pickerMenu()).not.toBeInTheDocument()
  await expect.element(page.getByRole('button', { name: 'Before editor' })).toHaveFocus()
})

it('passes Enter through as a newline and lets Tab exit cleanly when zero options match', async () => {
  await page.viewport(800, 600)
  await render(<PickerEditorHarness />)

  await editor().click()
  await userEvent.keyboard('/zzz')
  await expect.element(pickerMenu()).toBeVisible()
  await expect.element(pickerMenu().getByText('workflow.common.noVar')).toBeVisible()

  // Enter dismisses and inserts a real newline instead of hijacking editing.
  await userEvent.keyboard('{Enter}')
  await expect.element(pickerMenu()).not.toBeInTheDocument()
  await expectValue('/zzz\n')

  // Tab with zero matches dismisses and moves focus directly to the next outside control.
  await userEvent.keyboard('/zzz')
  await expect.element(pickerMenu().getByText('workflow.common.noVar')).toBeVisible()
  await userEvent.keyboard('{Tab}')
  await expect.element(pickerMenu()).not.toBeInTheDocument()
  await expect.element(page.getByRole('button', { name: 'Next action' })).toHaveFocus()
})

it('ignores navigation, Enter, and Escape while IME composition is active', async () => {
  await page.viewport(800, 600)
  await render(<PickerEditorHarness />)

  await editor().click()
  await userEvent.keyboard('/')
  await expect.element(pickerMenu().getByRole('option', { name: /alpha/ })).toBeVisible()

  const el = editor().element()
  el.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true }))
  for (const key of ['ArrowDown', 'Enter', 'Escape']) {
    el.dispatchEvent(
      new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, isComposing: true }),
    )
  }
  el.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true, data: '' }))

  await expect.element(pickerMenu()).toBeVisible()
  await expect
    .element(pickerMenu().getByRole('option', { name: /alpha/ }))
    .toHaveAttribute('aria-selected', 'true')
  await expectValue('/')
})
