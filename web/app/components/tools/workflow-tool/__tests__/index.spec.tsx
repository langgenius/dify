import type { ComponentProps } from 'react'
import { Sheet } from '@langgenius/dify-ui/sheet'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { createIconPickerEnvironment } from '@/test/icon-picker'
import { WorkflowToolSheetContent } from '../index'

type WorkflowToolPayload = ComponentProps<typeof WorkflowToolSheetContent>['payload']

function WorkflowToolSheet({
  onOpenChange,
  ...props
}: ComponentProps<typeof WorkflowToolSheetContent> & { onOpenChange?: (open: boolean) => void }) {
  const [{ Wrapper }] = useState(createIconPickerEnvironment)
  return (
    <Wrapper>
      <Sheet defaultOpen onOpenChange={onOpenChange}>
        <WorkflowToolSheetContent {...props} />
      </Sheet>
    </Wrapper>
  )
}

const mockToastNotify = vi.fn()
vi.mock('@/app/notifications', () => ({
  toast: {
    success: (message: string) => mockToastNotify({ type: 'success', message }),
    error: (message: string) => mockToastNotify({ type: 'error', message }),
  },
}))

vi.mock('@/app/components/plugins/hooks', () => {
  const tags = [
    { name: 'label1', label: 'Label 1' },
    { name: 'label2', label: 'Label 2' },
  ]
  return {
    useTags: () => ({
      tags,
      getTagLabel: (name: string) => tags.find((tag) => tag.name === name)?.label ?? name,
    }),
  }
})

const createPayload = (overrides: Partial<WorkflowToolPayload> = {}): WorkflowToolPayload => ({
  icon: { content: '🔧', background: '#ffffff' },
  label: 'My Tool',
  name: 'my_tool',
  description: 'Tool description',
  parameters: [
    { name: 'param1', description: 'Parameter 1', form: 'llm', required: true, type: 'string' },
  ],
  outputParameters: [
    { name: 'output1', description: 'Output 1' },
    { name: 'text', description: 'Reserved output duplicate' },
  ],
  labels: ['label1'],
  privacy_policy: '',
  workflow_app_id: 'workflow-app-1',
  workflow_tool_id: 'workflow-tool-1',
  ...overrides,
})

describe('WorkflowToolSheetContent', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('should create workflow tools with edited form values', async () => {
    const user = userEvent.setup()
    const onCreate = vi.fn()
    const onOpenChange = vi.fn()

    render(
      <WorkflowToolSheet
        isAdd
        payload={createPayload()}
        onOpenChange={onOpenChange}
        onCreate={onCreate}
      />,
    )

    await user.clear(screen.getByPlaceholderText('tools.createTool.toolNamePlaceHolder'))
    await user.type(
      screen.getByPlaceholderText('tools.createTool.toolNamePlaceHolder'),
      'Created Tool',
    )
    const tagsTrigger = screen.getByRole('combobox', { name: 'tools.createTool.toolInput.label' })
    expect(tagsTrigger).toHaveTextContent('Label 1')
    await user.click(tagsTrigger)
    await user.click(await screen.findByRole('option', { name: 'Label 2' }))
    await user.keyboard('{Escape}')
    await waitFor(() =>
      expect(screen.queryByRole('option', { name: 'Label 2' })).not.toBeInTheDocument(),
    )
    expect(onOpenChange).not.toHaveBeenCalled()
    expect(tagsTrigger).toHaveFocus()
    expect(tagsTrigger).toHaveTextContent('Label 1, Label 2')
    await user.click(screen.getByRole('button', { name: 'common.operation.save' }))

    expect(onCreate).toHaveBeenCalledWith(
      expect.objectContaining({
        workflow_app_id: 'workflow-app-1',
        label: 'Created Tool',
        icon: { content: '🔧', background: '#ffffff' },
        labels: ['label1', 'label2'],
      }),
    )
    expect(onCreate.mock.calls[0]![0]).not.toHaveProperty('outputParameters')
  })

  it('saves the confirmed icon without submitting the tool from the picker', async () => {
    const user = userEvent.setup()
    const onCreate = vi.fn()
    render(<WorkflowToolSheet isAdd payload={createPayload()} onCreate={onCreate} />)

    await user.click(screen.getByRole('button', { name: 'tools.createTool.changeIcon' }))
    await user.click(screen.getByRole('radio', { name: 'app.iconPicker.color.green' }))
    await user.click(screen.getByRole('button', { name: 'app.iconPicker.ok' }))
    expect(onCreate).not.toHaveBeenCalled()
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'app.iconPicker.title' }),
      ).not.toBeInTheDocument(),
    )
    await user.click(screen.getByRole('button', { name: 'common.operation.save' }))
    expect(onCreate).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ icon: { content: '🔧', background: '#F3FEE7' } }),
    )
  })

  it('should block invalid tool-call names before saving', async () => {
    const user = userEvent.setup()
    const onCreate = vi.fn()

    render(
      <WorkflowToolSheet isAdd payload={createPayload({ name: 'bad-name' })} onCreate={onCreate} />,
    )

    await user.click(screen.getByRole('button', { name: 'common.operation.save' }))

    expect(onCreate).not.toHaveBeenCalled()
    expect(mockToastNotify).toHaveBeenCalledWith(
      expect.objectContaining({
        type: 'error',
      }),
    )
  })

  it('should require confirmation before saving existing workflow tools', async () => {
    const user = userEvent.setup()
    const onSave = vi.fn()

    render(<WorkflowToolSheet payload={createPayload()} onSave={onSave} />)

    await user.click(screen.getByRole('button', { name: 'common.operation.save' }))
    expect(onSave).not.toHaveBeenCalled()
    await user.click(
      within(screen.getByRole('dialog', { name: 'tools.createTool.confirmTitle' })).getByRole(
        'button',
        { name: 'common.operation.cancel' },
      ),
    )
    await waitFor(() =>
      expect(
        screen.queryByRole('dialog', { name: 'tools.createTool.confirmTitle' }),
      ).not.toBeInTheDocument(),
    )
    expect(onSave).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'common.operation.save' }))
    await user.click(screen.getByRole('button', { name: 'common.operation.confirm' }))

    await waitFor(() => {
      expect(onSave).toHaveBeenCalledWith(
        expect.objectContaining({
          workflow_tool_id: 'workflow-tool-1',
          name: 'my_tool',
        }),
      )
    })
  })

  it('should not show output warnings when names are valid and unique', () => {
    render(
      <WorkflowToolSheet
        isAdd
        payload={createPayload({
          outputParameters: [{ name: 'answer', description: 'Valid output' }],
        })}
        onCreate={vi.fn()}
      />,
    )

    expect(
      screen.queryByRole('button', {
        name: 'answer',
      }),
    ).not.toBeInTheDocument()
  })

  it('should show one reserved-name warning on the user output only', () => {
    render(<WorkflowToolSheet isAdd payload={createPayload()} onCreate={vi.fn()} />)

    const userOutputRow = screen.getByRole('row', { name: /text.*Reserved output duplicate/ })
    expect(
      within(userOutputRow).getByRole('button', {
        name: 'text',
      }),
    ).toBeInTheDocument()

    const reservedOutputRow = screen.getByRole('row', {
      name: /text.*tools\.createTool\.toolOutput\.reserved.*string/,
    })
    expect(within(reservedOutputRow).queryByRole('button')).not.toBeInTheDocument()
  })

  it('should identify the End node sources for duplicate outputs', async () => {
    const user = userEvent.setup()
    const outputParameters: WorkflowToolPayload['outputParameters'] = [
      {
        name: 'result',
        description: 'Success output',
        source: { nodeId: 'end-success', nodeTitle: 'Success End', outputIndex: 0 },
      },
      {
        name: 'result',
        description: 'Fallback output',
        source: { nodeId: 'end-fallback', nodeTitle: 'Fallback End', outputIndex: 0 },
      },
    ]

    render(
      <WorkflowToolSheet isAdd payload={createPayload({ outputParameters })} onCreate={vi.fn()} />,
    )

    expect(
      screen.getByRole('row', { name: /result.*Success End.*Success output/ }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('row', { name: /result.*Fallback End.*Fallback output/ }),
    ).toBeInTheDocument()

    const duplicateWarnings = screen.getAllByRole('button', {
      name: 'result',
    })
    expect(duplicateWarnings).toHaveLength(2)

    await user.click(duplicateWarnings[0]!)

    const duplicateDetails = (await screen.findAllByRole('dialog')).find((dialog) =>
      within(dialog).queryByText(/workflow\.errorMsg\.duplicateOutputVariable/),
    )!
    expect(duplicateDetails).toHaveTextContent('Success End')
    expect(duplicateDetails).toHaveTextContent('Fallback End')
  })

  it('does not warn on duplicate names proven safe by the workflow graph', () => {
    const outputParameters: WorkflowToolPayload['outputParameters'] = [
      {
        name: 'result',
        description: 'True output',
        source: { nodeId: 'end-true', nodeTitle: 'True End', outputIndex: 0 },
      },
      {
        name: 'result',
        description: 'False output',
        source: { nodeId: 'end-false', nodeTitle: 'False End', outputIndex: 0 },
      },
    ]

    render(
      <WorkflowToolSheet
        isAdd
        payload={createPayload({ outputParameters })}
        nonConflictingOutputNames={['result']}
        onCreate={vi.fn()}
      />,
    )

    expect(screen.getAllByRole('row', { name: /result/ })).toHaveLength(2)
    expect(screen.queryByRole('button', { name: 'result' })).not.toBeInTheDocument()
  })

  it('shows the type guidance, not the unique-name warning, for a name that only clashes on type', async () => {
    const user = userEvent.setup()
    const outputParameters: WorkflowToolPayload['outputParameters'] = [
      {
        name: 'result',
        description: 'True output',
        source: { nodeId: 'end-true', nodeTitle: 'True End', outputIndex: 0 },
      },
      {
        name: 'result',
        description: 'False output',
        source: { nodeId: 'end-false', nodeTitle: 'False End', outputIndex: 0 },
      },
    ]

    render(
      <WorkflowToolSheet
        isAdd
        payload={createPayload({ outputParameters })}
        outputTypeConflicts={new Map([['result', ['object', 'string']]])}
        onCreate={vi.fn()}
      />,
    )

    const warnings = screen.getAllByRole('button', { name: 'result' })
    expect(warnings).toHaveLength(2)
    await user.click(warnings[0]!)

    const dialogs = await screen.findAllByRole('dialog')
    expect(
      dialogs.some((dialog) =>
        within(dialog).queryByText(/workflow\.errorMsg\.conflictingOutputVariableTypes/),
      ),
    ).toBe(true)
    expect(
      dialogs.some((dialog) =>
        within(dialog).queryByText(/workflow\.errorMsg\.duplicateOutputVariable/),
      ),
    ).toBe(false)
  })

  it('renders a valid unique output named after an Object.prototype property without crashing', () => {
    render(
      <WorkflowToolSheet
        isAdd
        payload={createPayload({
          outputParameters: [
            { name: 'constructor', description: 'Unique constructor output' },
            { name: 'toString', description: 'Unique toString output' },
          ],
        })}
        outputTypeConflicts={new Map()}
        onCreate={vi.fn()}
      />,
    )

    expect(
      screen.getByRole('row', { name: /constructor.*Unique constructor output/ }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('row', { name: /toString.*Unique toString output/ }),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'constructor' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'toString' })).not.toBeInTheDocument()
  })

  it('should combine reserved-name and duplicate-name issues into one warning per user output', async () => {
    const user = userEvent.setup()
    const outputParameters: WorkflowToolPayload['outputParameters'] = [
      {
        name: 'text',
        description: 'Success output',
        source: { nodeId: 'end-success', nodeTitle: 'Output', outputIndex: 0 },
      },
      {
        name: 'text',
        description: 'Fallback output',
        source: { nodeId: 'end-fallback', nodeTitle: 'Output', outputIndex: 0 },
      },
    ]

    render(
      <WorkflowToolSheet isAdd payload={createPayload({ outputParameters })} onCreate={vi.fn()} />,
    )

    const issueWarnings = screen.getAllByRole('button', {
      name: 'text',
    })
    expect(issueWarnings).toHaveLength(2)

    await user.click(issueWarnings[0]!)

    const issueDetails = (await screen.findAllByRole('dialog')).find((dialog) =>
      within(dialog).queryByText('tools.createTool.toolOutput.reservedParameterDuplicateTip'),
    )!
    expect(issueDetails).toHaveTextContent(
      'tools.createTool.toolOutput.reservedParameterDuplicateTip',
    )
    expect(issueDetails).toHaveTextContent('workflow.errorMsg.duplicateOutputVariable')
    expect(issueDetails).toHaveTextContent('Output (1/2)')
    expect(issueDetails).toHaveTextContent('Output (2/2)')
    expect(issueDetails).not.toHaveTextContent('end-succ')
    expect(issueDetails).not.toHaveTextContent('end-fall')

    expect(screen.getByRole('row', { name: /Output \(1\/2\).*Success output/ })).toBeInTheDocument()
    expect(
      screen.getByRole('row', { name: /Output \(2\/2\).*Fallback output/ }),
    ).toBeInTheDocument()

    const reservedOutputRow = screen.getByRole('row', {
      name: /text.*tools\.createTool\.toolOutput\.reserved.*string/,
    })
    expect(within(reservedOutputRow).queryByRole('button')).not.toBeInTheDocument()
  })

  it('should keep schema-derived outputs compact when source metadata is unavailable', () => {
    render(
      <WorkflowToolSheet
        payload={createPayload({
          outputParameters: undefined,
          tool: {
            output_schema: {
              type: 'object',
              properties: {
                answer: {
                  type: 'string',
                  description: 'Published answer',
                },
              },
            },
          },
        })}
        onSave={vi.fn()}
      />,
    )

    expect(screen.getByRole('row', { name: /answer string Published answer/ })).toBeInTheDocument()
    expect(screen.queryByText('tools.createTool.toolOutput.sourceNode')).not.toBeInTheDocument()
  })
})
