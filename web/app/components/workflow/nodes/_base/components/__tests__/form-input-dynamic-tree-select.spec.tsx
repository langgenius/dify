import type { FormOption } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import FormInputDynamicTreeSelect from '../form-input-dynamic-tree-select'

const treeOptions = [
  {
    value: 'parent-a',
    label: { en_US: 'Parent A' },
    children: [
      {
        value: 'child-a1',
        label: { en_US: 'Child A1' },
      },
      {
        value: 'child-a2',
        label: { en_US: 'Child A2' },
      },
    ],
  },
  {
    value: 'parent-b',
    label: { en_US: 'Parent B' },
  },
] as FormOption[]

const StatefulTreeSelect = ({
  initialValue,
  multiple = false,
}: {
  initialValue?: string[]
  multiple?: boolean
}) => {
  const [value, setValue] = useState<string[]>(() => initialValue ?? [])
  return (
    <FormInputDynamicTreeSelect
      language="en_US"
      options={treeOptions}
      value={value}
      multiple={multiple}
      onChange={setValue}
      placeholder="Pick one"
    />
  )
}

describe('FormInputDynamicTreeSelect', () => {
  it('should render placeholder when no value is selected', () => {
    render(
      <FormInputDynamicTreeSelect
        language="en_US"
        options={treeOptions}
        value={[]}
        onChange={vi.fn()}
        placeholder="Pick one"
      />,
    )

    expect(screen.getByRole('button', { name: 'Pick one' })).toBeInTheDocument()
  })

  it('should update single selection and close popover when multiple is false', async () => {
    render(<StatefulTreeSelect />)

    fireEvent.click(screen.getByRole('button', { name: 'Pick one' }))
    fireEvent.click(screen.getByRole('button', { name: 'Child A1' }))

    await waitFor(() => {
      expect(screen.queryByRole('button', { name: 'Child A2' })).not.toBeInTheDocument()
    })
    expect(screen.getByRole('button', { name: 'Child A1' })).toHaveFocus()
  })

  it('should toggle multiple values when multiple is true', () => {
    render(<StatefulTreeSelect multiple />)

    fireEvent.click(screen.getByRole('button', { name: 'Pick one' }))
    fireEvent.click(
      within(screen.getByRole('group', { name: 'Pick one' })).getByRole('button', {
        name: 'Parent A',
      }),
    )
    expect(screen.getByRole('button', { name: 'Parent A', expanded: true })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Parent B' }))
    expect(screen.getByRole('button', { name: 'Parent A, Parent B' })).toBeInTheDocument()

    fireEvent.click(
      within(screen.getByRole('group', { name: 'Pick one' })).getByRole('button', {
        name: 'Parent A',
      }),
    )
    expect(screen.getByRole('button', { name: 'Parent B', expanded: true })).toBeInTheDocument()
  })

  it('should show a loading label and a count when more than two nodes are selected', () => {
    const onPanelOpenChange = vi.fn()
    const { rerender } = render(
      <FormInputDynamicTreeSelect
        language="en_US"
        options={treeOptions}
        value={['missing', '']}
        onChange={vi.fn()}
        onPanelOpenChange={onPanelOpenChange}
        placeholder="Pick one"
        isLoading
      />,
    )

    expect(screen.getByRole('button', { name: 'common.dynamicSelect.loading' })).toBeEnabled()

    rerender(
      <FormInputDynamicTreeSelect
        language="en_US"
        options={treeOptions}
        value={['parent-a', 'parent-b', 'child-a1', '']}
        onChange={vi.fn()}
        onPanelOpenChange={onPanelOpenChange}
        placeholder="Pick one"
      />,
    )

    fireEvent.click(
      screen.getByRole('button', { name: 'common.dynamicSelect.selected:{"count":3}' }),
    )
    expect(onPanelOpenChange).toHaveBeenCalledWith(true)
  })

  it('returns focus on Escape while loading and announces completion in the same status region', async () => {
    const user = userEvent.setup()
    const props = { language: 'en_US', options: [], onChange: vi.fn(), placeholder: 'Pick one' }
    const { rerender } = render(<FormInputDynamicTreeSelect {...props} isLoading />)
    const trigger = screen.getByRole('button')
    await user.click(trigger)
    await user.keyboard('{Escape}')
    await waitFor(() => expect(trigger).toHaveFocus())
    await user.keyboard('{Enter}')
    const status = await screen.findByRole('status')
    expect(status).toHaveTextContent('common.dynamicSelect.loading')
    expect(screen.queryByText('common.dynamicSelect.noData')).not.toBeInTheDocument()
    rerender(<FormInputDynamicTreeSelect {...props} />)
    expect(screen.getByRole('status')).toBe(status)
    expect(status).toHaveTextContent('common.dynamicSelect.noData')
    rerender(<FormInputDynamicTreeSelect {...props} isError />)
    expect(status).toHaveTextContent('common.dynamicSelect.error')
    rerender(<FormInputDynamicTreeSelect {...props} options={treeOptions} />)
    expect(status).toHaveTextContent('common.dynamicSelect.loaded')
  })

  it('should collapse and expand a parent via the dedicated toggle button', () => {
    render(<StatefulTreeSelect />)

    fireEvent.click(screen.getByRole('button', { name: 'Pick one' }))
    expect(screen.getByRole('button', { name: 'Child A1' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'share.chat.collapse Parent A' }))
    expect(screen.queryByRole('button', { name: 'Child A1' })).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'share.chat.expand Parent A' }))
    expect(screen.getByRole('button', { name: 'Child A1' })).toBeInTheDocument()
  })
})
