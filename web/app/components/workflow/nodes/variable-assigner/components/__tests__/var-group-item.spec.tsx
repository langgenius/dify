import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { createNode } from '@/app/components/workflow/__tests__/fixtures'
import { BlockEnum, VarType } from '@/app/components/workflow/types'
import { renderAssigner as renderWorkflowFlowComponent } from '../../__tests__/test-helpers'
import VarGroupItem from '../var-group-item'

it('normalizes spaces when renaming a variable group', async () => {
  const user = userEvent.setup()
  const onGroupNameChange = vi.fn()
  function Harness() {
    const [name, setName] = useState('Group_A')
    return (
      <VarGroupItem
        readOnly={false}
        nodeId="node-1"
        payload={{ group_name: name, output_type: VarType.any, variables: [] }}
        onChange={vi.fn()}
        groupEnabled
        availableVars={[]}
        onGroupNameChange={(next) => {
          setName(next)
          onGroupNameChange(next)
        }}
      />
    )
  }
  renderWorkflowFlowComponent(<Harness />, {
    nodes: [
      createNode({
        id: 'node-1',
        data: { type: BlockEnum.VariableAssigner, title: 'Variable Assigner' },
      }),
    ],
    edges: [],
    hooksStoreProps: {},
  })

  await user.click(screen.getByText('Group_A'))
  await user.type(screen.getByDisplayValue('Group_A'), ' renamed')
  await user.tab()
  expect(onGroupNameChange).toHaveBeenLastCalledWith('Group_A_renamed')
  expect(screen.getByText('Group_A_renamed')).toBeInTheDocument()
})

it('opens inline group renaming via keyboard Tab and Enter when editable, and omits the button when readOnly', async () => {
  const user = userEvent.setup()
  const onGroupNameChange = vi.fn()
  function Harness() {
    const [name, setName] = useState('Group_B')
    return (
      <VarGroupItem
        readOnly={false}
        nodeId="node-1"
        payload={{ group_name: name, output_type: VarType.any, variables: [] }}
        onChange={vi.fn()}
        groupEnabled
        availableVars={[]}
        onGroupNameChange={(next) => {
          setName(next)
          onGroupNameChange(next)
        }}
      />
    )
  }
  const flowProps = {
    nodes: [
      createNode({
        id: 'node-1',
        data: { type: BlockEnum.VariableAssigner, title: 'Variable Assigner' },
      }),
    ],
    edges: [],
    hooksStoreProps: {},
  }
  const { rerender } = renderWorkflowFlowComponent(<Harness />, flowProps)

  const groupButton = screen.getByRole('button', { name: 'Group_B' })
  groupButton.focus()
  await user.keyboard('{Enter}')
  const input = screen.getByDisplayValue('Group_B')
  expect(input).toHaveFocus()
  await user.keyboard(' next{Enter}')
  expect(onGroupNameChange).toHaveBeenLastCalledWith('Group_B_next')

  rerender(
    <VarGroupItem
      readOnly={true}
      nodeId="node-1"
      payload={{ group_name: 'Group_C', output_type: VarType.any, variables: [] }}
      onChange={vi.fn()}
      groupEnabled
      availableVars={[]}
      onGroupNameChange={onGroupNameChange}
    />,
  )
  expect(screen.queryByRole('button', { name: 'Group_C' })).not.toBeInTheDocument()
  expect(screen.getByText('Group_C')).toBeInTheDocument()
})
