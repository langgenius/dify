import type { KnowledgeBaseOption } from '../knowledge-base-options'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { KnowledgeBasePicker } from '../knowledge-base-picker'

const options: KnowledgeBaseOption[] = ['Handbook', 'Finance', 'Board'].map((name) => ({
  id: name.toLowerCase(),
  name,
  description: null,
}))

function Picker({
  initialValue,
  onChange,
}: {
  initialValue: string[]
  onChange: (value: string[]) => void
}) {
  const [value, setValue] = useState(initialValue)
  return (
    <KnowledgeBasePicker
      blocked={new Set(['board'])}
      options={options}
      value={value}
      onChange={(next) => {
        setValue(next)
        onChange(next)
      }}
    />
  )
}

// spec: knowledge-agent-access/blocked-knowledge-base-in-the-picker
// spec: knowledge-agent-access/select-all
it('selects every allowed base while keeping choices from pages not loaded yet', async () => {
  const user = userEvent.setup()
  const onChange = vi.fn()
  render(<Picker initialValue={['archive', 'handbook']} onChange={onChange} />)

  expect(screen.getByRole('group', { name: 'knowledgeSpace.agents.knowledgeBases' })).toBeVisible()
  const selectAll = screen.getByRole('checkbox', { name: 'knowledgeSpace.agents.selectAll' })
  expect(selectAll).toHaveAttribute('data-indeterminate')
  expect(screen.getByRole('checkbox', { name: /Board/ })).toHaveAttribute('aria-disabled', 'true')

  await user.click(selectAll)
  expect(onChange).toHaveBeenLastCalledWith(['archive', 'handbook', 'finance'])
  expect(selectAll).toBeChecked()

  await user.click(selectAll)
  expect(onChange).toHaveBeenLastCalledWith(['archive'])
  expect(screen.getByRole('checkbox', { name: /Handbook/ })).not.toBeChecked()
})

// spec: knowledge-agent-access/blocked-knowledge-base-in-the-picker
it('disables select all when every listed base is blocked', () => {
  render(
    <KnowledgeBasePicker
      blocked={new Set(options.map((option) => option.id))}
      options={options}
      value={[]}
      onChange={vi.fn()}
    />,
  )

  const selectAll = screen.getByRole('checkbox', { name: 'knowledgeSpace.agents.selectAll' })
  expect(selectAll).not.toBeChecked()
  expect(selectAll).toHaveAttribute('aria-disabled', 'true')
})
