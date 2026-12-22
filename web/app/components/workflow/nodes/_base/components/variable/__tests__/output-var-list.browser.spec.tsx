import type { OutputVar } from '../../../../code/types'
import { useState } from 'react'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { VarType } from '@/app/components/workflow/types'
import OutputVarList from '../output-var-list'

const initialOutputs: OutputVar = {
  yx2: { type: VarType.number, children: null },
  var_2: { type: VarType.string, children: null },
}

function OutputEditor({ onChange }: { onChange: (outputs: OutputVar) => void }) {
  const [outputs, setOutputs] = useState(initialOutputs)
  const [orders, setOrders] = useState(Object.keys(initialOutputs))

  return (
    <OutputVarList
      readonly={false}
      outputs={outputs}
      outputKeyOrders={orders}
      onChange={(next, index, key) => {
        onChange(next)
        setOutputs(next)
        setOrders(orders.map((current, i) => (i === index ? key! : current)))
      }}
      onRemove={() => {}}
    />
  )
}

it('keeps the existing output when a rename passes through its name', async () => {
  const onChange = vi.fn()
  const screen = await render(<OutputEditor onChange={onChange} />)
  const editedName = screen.getByRole('textbox').nth(1)

  await editedName.fill('yx2')
  expect(onChange).not.toHaveBeenCalled()
  await expect.element(editedName).toHaveValue('yx2')
  await expect.element(editedName).toHaveAttribute('aria-invalid', 'true')
  await expect.element(editedName).toHaveAccessibleDescription(/keyAlreadyExists/)

  await userEvent.keyboard('{Backspace}3')
  await expect.element(editedName).toHaveValue('yx3')
  await expect.element(editedName).not.toHaveAttribute('aria-invalid', 'true')
  expect(onChange).toHaveBeenLastCalledWith({
    yx2: initialOutputs.yx2,
    yx3: initialOutputs.var_2,
  })
})

it('restores the saved name when leaving an invalid edit', async () => {
  const onChange = vi.fn()
  const screen = await render(<OutputEditor onChange={onChange} />)
  const editedName = screen.getByRole('textbox').nth(1)

  await editedName.fill('')
  expect(onChange).not.toHaveBeenCalled()
  await expect.element(editedName).toHaveValue('')
  await screen.getByRole('textbox').first().click()
  await expect.element(editedName).toHaveValue('var_2')
  expect(onChange).not.toHaveBeenCalled()
})
