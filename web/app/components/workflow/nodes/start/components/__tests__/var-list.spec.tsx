import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { InputVarType } from '@/app/components/workflow/types'
import VarList from '../var-list'

vi.mock('@/app/components/app/configuration/config-var/config-modal', () => ({
  default: () => null,
}))

it('tabs to the reorder handle before the variable edit and remove actions', async () => {
  const user = userEvent.setup()
  render(
    <VarList
      readonly={false}
      list={['alpha', 'beta'].map((variable) => ({
        variable,
        label: variable,
        type: InputVarType.textInput,
        required: false,
      }))}
      onChange={vi.fn()}
    />,
  )
  const handles = screen.getAllByRole('button', { pressed: false })
  const editButtons = screen.getAllByRole('button', { name: 'common.operation.edit' })
  const removeButtons = screen.getAllByRole('button', { name: 'common.operation.remove' })

  await user.tab()
  expect(handles[0]).toHaveFocus()
  await user.tab()
  expect(editButtons[0]).toHaveFocus()
  await user.tab()
  expect(removeButtons[0]).toHaveFocus()
  await user.tab()
  expect(handles[1]).toHaveFocus()
})
