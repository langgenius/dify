import type { HumanInputSharedPanelConfig } from '../panel-sections'
import type { HumanInputSharedNodeType, UserAction } from '../types'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { StrictMode, useState } from 'react'
import { BlockEnum } from '@/app/components/workflow/types'
import HumanInputSharedPanelSections from '../panel-sections'
import { UserActionButtonType } from '../types'

vi.mock('@/app/components/workflow/store/workflow', () => ({
  useStore: (
    selector: (state: { workflowCanvasWidth?: number; otherPanelWidth: number }) => unknown,
  ) => selector({ otherPanelWidth: 0 }),
}))

vi.mock('@/app/components/workflow/nodes/_base/hooks/use-available-var-list', () => ({
  default: () => ({ availableVars: [], availableNodesWithParent: [] }),
}))

// Keep the action list and its inputs real; the rich form editor is unrelated to action editing.
vi.mock('../../components/form-content', () => ({ default: () => null }))
vi.mock('../../components/form-content-preview', () => ({ FormContentPreviewTrigger: () => null }))

const initialActions: UserAction[] = [
  { id: 'approve', title: 'Approve', button_style: UserActionButtonType.Primary },
  { id: 'defer', title: 'Defer', button_style: UserActionButtonType.Accent },
  { id: 'reject', title: 'Reject', button_style: UserActionButtonType.Default },
]

const ActionPanel = ({ actions: startingActions = initialActions }: { actions?: UserAction[] }) => {
  const [actions, setActions] = useState(startingActions)
  const config: HumanInputSharedPanelConfig<HumanInputSharedNodeType> = {
    inputs: {
      title: 'Human Input',
      desc: '',
      type: BlockEnum.HumanInput,
      form_content: '',
      inputs: [],
      user_actions: actions,
      timeout: 1,
      timeout_unit: 'hour',
    },
    readOnly: false,
    editorKey: 0,
    structuredOutputCollapsed: true,
    setStructuredOutputCollapsed: vi.fn(),
    handleUserActionAdd: (action) => setActions((current) => [...current, action]),
    handleUserActionChange: (index, action) =>
      setActions((current) =>
        current.map((item, itemIndex) => (itemIndex === index ? action : item)),
      ),
    handleUserActionDelete: (id) =>
      setActions((current) => current.filter((action) => action.id !== id)),
    handleTimeoutChange: vi.fn(),
    handleFormContentChange: vi.fn(),
    handleFormInputsChange: vi.fn(),
    handleFormInputItemRename: vi.fn(),
    handleFormInputItemRemove: vi.fn(),
  }

  return (
    <HumanInputSharedPanelSections
      id="human-input"
      config={config}
      availableVars={[]}
      availableNodes={[]}
    />
  )
}

const getActionIds = () =>
  screen.getAllByRole('textbox', {
    name: 'workflowHumanInput.nodes.humanInput.userActions.actionNamePlaceholder',
  })
const getActionTitles = () =>
  screen.getAllByRole('textbox', {
    name: 'workflowHumanInput.nodes.humanInput.userActions.buttonTextPlaceholder',
  })

describe('HumanInputSharedPanelSections action editing', () => {
  it('adds an unused action ID after deleting an earlier action', async () => {
    const user = userEvent.setup()
    render(<ActionPanel actions={[]} />)

    const addAction = screen.getByRole('button', { name: 'common.operation.add' })
    await user.click(addAction)
    await user.click(addAction)
    await user.click(addAction)
    await user.click(screen.getAllByRole('button', { name: 'common.operation.delete' })[1]!)
    await user.click(addAction)

    expect(getActionIds()).toHaveLength(3)
    expect(getActionIds()[0]).toHaveValue('action_1')
    expect(getActionIds()[1]).toHaveValue('action_3')
    expect(getActionIds()[2]).toHaveValue('action_4')
  })

  it('uses the current action IDs after a manual rename', async () => {
    const user = userEvent.setup()
    render(<ActionPanel />)

    await user.clear(screen.getByDisplayValue('approve'))
    await user.keyboard('action_4')
    await user.click(screen.getByRole('button', { name: 'common.operation.add' }))

    expect(getActionIds()[0]).toHaveValue('action_4')
    expect(getActionIds()[3]).toHaveValue('action_5')
  })

  it('keeps the previous action ID when pasting the system timeout handle', async () => {
    const user = userEvent.setup()
    render(<ActionPanel />)

    const input = screen.getByDisplayValue('approve')
    await user.click(input)
    await user.keyboard('{Control>}a{/Control}')
    await user.paste('__timeout')

    expect(input).toHaveValue('approve')
    expect(getActionIds()[1]).toHaveValue('defer')
    expect(getActionIds()[2]).toHaveValue('reject')
    expect(input).toHaveFocus()
  })

  it('keeps focus while typing an action ID across controlled updates', async () => {
    const user = userEvent.setup()
    render(<ActionPanel />)

    const input = screen.getByDisplayValue('approve')
    await user.click(input)
    await user.keyboard('{End}_review')

    expect(getActionIds()[0]).toHaveValue('approve_review')
    expect(input).toHaveFocus()
    expect(getActionTitles()[0]).toHaveValue('Approve')
    expect(getActionIds()[1]).toHaveValue('defer')
  })

  it('keeps focus when clearing an action ID and typing its replacement', async () => {
    const user = userEvent.setup()
    render(<ActionPanel />)

    const input = screen.getByDisplayValue('approve')
    await user.clear(input)
    expect(input).toHaveFocus()
    await user.keyboard('confirm')

    expect(getActionIds()[0]).toHaveValue('confirm')
    expect(input).toHaveFocus()
  })

  it('edits the correct remaining action after deleting the middle row', async () => {
    const user = userEvent.setup()
    render(<ActionPanel />)

    await user.click(screen.getAllByRole('button', { name: 'common.operation.delete' })[1]!)
    expect(getActionIds()).toHaveLength(2)
    expect(getActionIds()[1]).toHaveValue('reject')
    expect(getActionTitles()[1]).toHaveValue('Reject')

    await user.click(screen.getByDisplayValue('reject'))
    await user.keyboard('{End}_review')
    await user.clear(screen.getByDisplayValue('Reject'))
    await user.keyboard('Request changes')

    expect(getActionIds()[1]).toHaveValue('reject_review')
    expect(getActionTitles()[1]).toHaveValue('Request changes')
    expect(getActionIds()[0]).toHaveValue('approve')
    expect(getActionTitles()[0]).toHaveValue('Approve')
  })
})

it.each([0, 1, 2])(
  'keeps keyboard focus on a surviving action after deleting row %s',
  async (index) => {
    const user = userEvent.setup()
    render(<ActionPanel />)
    const expected = initialActions[index === 2 ? 1 : index + 1]!.id
    await user.click(screen.getAllByRole('button', { name: 'common.operation.delete' })[index]!)
    expect(screen.getByDisplayValue(expected)).toHaveFocus()
  },
)

it('returns focus to Add when the last action is removed', async () => {
  const user = userEvent.setup()
  render(<ActionPanel actions={[initialActions[0]!]} />)
  await user.click(screen.getByRole('button', { name: 'common.operation.delete' }))
  expect(screen.getByRole('button', { name: 'common.operation.add' })).toHaveFocus()
})

describe('HumanInputSharedPanelSections collaboration replacement updates', () => {
  const ControlledActionPanel = ({
    initial = initialActions,
    onReady,
  }: {
    initial?: UserAction[]
    onReady?: (controls: { syncClonedActions: () => void; remoteDeleteFirst: () => void }) => void
  }) => {
    const [actions, setActions] = useState(initial)
    onReady?.({
      syncClonedActions: () => setActions((current) => current.map((action) => ({ ...action }))),
      remoteDeleteFirst: () =>
        setActions((current) => current.slice(1).map((action) => ({ ...action }))),
    })
    const config: HumanInputSharedPanelConfig<HumanInputSharedNodeType> = {
      inputs: {
        title: 'Human Input',
        desc: '',
        type: BlockEnum.HumanInput,
        form_content: '',
        inputs: [],
        user_actions: actions,
        timeout: 1,
        timeout_unit: 'hour',
      },
      readOnly: false,
      editorKey: 0,
      structuredOutputCollapsed: true,
      setStructuredOutputCollapsed: vi.fn(),
      handleUserActionAdd: (action) => setActions((current) => [...current, action]),
      handleUserActionChange: (index, action) =>
        setActions((current) =>
          current.map((item, itemIndex) => (itemIndex === index ? action : item)),
        ),
      handleUserActionDelete: (id) =>
        setActions((current) => current.filter((action) => action.id !== id)),
      handleTimeoutChange: vi.fn(),
      handleFormContentChange: vi.fn(),
      handleFormInputsChange: vi.fn(),
      handleFormInputItemRename: vi.fn(),
      handleFormInputItemRemove: vi.fn(),
    }

    return (
      <HumanInputSharedPanelSections
        id="human-input"
        config={config}
        availableVars={[]}
        availableNodes={[]}
      />
    )
  }

  it('preserves row DOM identity and input focus across cloned collaboration updates', async () => {
    const user = userEvent.setup()
    let controls: { syncClonedActions: () => void; remoteDeleteFirst: () => void } | undefined
    render(
      <StrictMode>
        <ControlledActionPanel
          onReady={(c) => {
            controls = c
          }}
        />
      </StrictMode>,
    )

    const approveInput = screen.getByDisplayValue('approve')
    await user.click(approveInput)
    expect(approveInput).toHaveFocus()

    act(() => {
      controls?.syncClonedActions()
    })

    expect(screen.getByDisplayValue('approve')).toBe(approveInput)
    expect(approveInput).toHaveFocus()
  })

  it('preserves row DOM identity and focus across cloned updates while an action ID is temporarily empty', async () => {
    const user = userEvent.setup()
    let controls: { syncClonedActions: () => void; remoteDeleteFirst: () => void } | undefined
    render(
      <ControlledActionPanel
        onReady={(c) => {
          controls = c
        }}
      />,
    )

    const approveInput = screen.getByDisplayValue('approve')
    await user.clear(approveInput)
    expect(approveInput).toHaveValue('')
    expect(approveInput).toHaveFocus()

    act(() => {
      controls?.syncClonedActions()
    })

    expect(getActionIds()[0]).toBe(approveInput)
    expect(approveInput).toHaveFocus()
    expect(getActionTitles()[0]).toHaveValue('Approve')
  })

  it('preserves surviving row DOM identity when a remote update clones actions and removes an earlier row', () => {
    let controls: { syncClonedActions: () => void; remoteDeleteFirst: () => void } | undefined
    render(
      <ControlledActionPanel
        onReady={(c) => {
          controls = c
        }}
      />,
    )

    const deferInput = screen.getByDisplayValue('defer')
    const rejectInput = screen.getByDisplayValue('reject')

    act(() => {
      controls?.remoteDeleteFirst()
    })

    expect(screen.getByDisplayValue('defer')).toBe(deferInput)
    expect(screen.getByDisplayValue('reject')).toBe(rejectInput)
  })
})
