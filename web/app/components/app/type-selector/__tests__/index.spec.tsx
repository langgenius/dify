import type { AppType } from '@/app/components/apps/app-type'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import AppTypeSelector from '../index'

it('adds and removes selected app types, then clears them from outside the list', async () => {
  const user = userEvent.setup()
  const onChange = vi.fn()
  function Types() {
    const [value, setValue] = useState<readonly AppType[]>([])
    return (
      <AppTypeSelector
        value={value}
        onChange={(next) => {
          setValue(next)
          onChange(next)
        }}
      />
    )
  }
  render(<Types />)
  const trigger = screen.getByRole('combobox', { name: 'app.studio.filters.types' })
  expect(trigger).toHaveTextContent('app.typeSelector.all')

  await user.click(trigger)
  await user.click(await screen.findByRole('option', { name: 'app.typeSelector.workflow' }))
  expect(onChange).toHaveBeenLastCalledWith(['workflow'])
  await user.click(screen.getByRole('option', { name: 'app.typeSelector.agent' }))
  expect(onChange).toHaveBeenLastCalledWith(['workflow', 'agent-chat'])
  expect(screen.getByRole('option', { name: 'app.typeSelector.workflow' })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  await user.click(screen.getByRole('option', { name: 'app.typeSelector.workflow' }))
  expect(onChange).toHaveBeenLastCalledWith(['agent-chat'])
  await user.keyboard('{Escape}')

  await user.click(screen.getByRole('button', { name: 'common.operation.clear' }))
  expect(onChange).toHaveBeenLastCalledWith([])
  expect(trigger).toHaveTextContent('app.typeSelector.all')
  expect(screen.queryByRole('button', { name: 'common.operation.clear' })).not.toBeInTheDocument()
})
