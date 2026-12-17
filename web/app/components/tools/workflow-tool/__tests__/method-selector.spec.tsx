import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vite-plus/test'
import MethodSelector from '../method-selector'

describe('MethodSelector', () => {
  it.each([
    ['llm', 'form', 'tools.createTool.toolInput.methodSettingTip'],
    ['form', 'llm', 'tools.createTool.toolInput.methodParameterTip'],
  ])('selects %s from the open menu', async (value, nextValue, optionTip) => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    const currentLabel =
      value === 'llm'
        ? 'tools.createTool.toolInput.methodParameter'
        : 'tools.createTool.toolInput.methodSetting'
    const nextLabel =
      nextValue === 'llm'
        ? 'tools.createTool.toolInput.methodParameter'
        : 'tools.createTool.toolInput.methodSetting'
    const { rerender } = render(<MethodSelector value={value} onChange={onChange} />)

    await user.click(screen.getByRole('button', { name: currentLabel }))
    expect(
      await screen.findByRole('menuitemradio', { name: new RegExp(currentLabel) }),
    ).toBeChecked()
    await user.click(screen.getByRole('menuitemradio', { name: new RegExp(optionTip) }))

    expect(onChange).toHaveBeenCalledWith(nextValue)
    await waitFor(() => expect(screen.queryByText(optionTip)).not.toBeInTheDocument())
    rerender(<MethodSelector value={nextValue} onChange={onChange} />)
    expect(screen.getByRole('button', { name: nextLabel })).toBeInTheDocument()
  })
})
