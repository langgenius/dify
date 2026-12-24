import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vite-plus/test'
import { usePluginPageContext } from '../context'
import { PluginPageContextProvider } from '../context-provider'

const Consumer = () => {
  const selectedItem = usePluginPageContext((v) => v.selectedItem)
  const setSelectedItem = usePluginPageContext((v) => v.setSelectedItem)

  return (
    <div>
      <output aria-label="Selected item">
        {selectedItem ? `${selectedItem.type}:${selectedItem.id}` : 'none'}
      </output>
      <button
        type="button"
        onClick={() => setSelectedItem({ type: 'builtinTool', id: 'builtin-1' })}
      >
        select builtin tool
      </button>
      <button type="button" onClick={() => setSelectedItem({ type: 'plugin', id: 'plugin-1' })}>
        select plugin
      </button>
    </div>
  )
}

describe('PluginPageContextProvider', () => {
  it('replaces the selected item', async () => {
    const user = userEvent.setup()

    render(
      <PluginPageContextProvider>
        <Consumer />
      </PluginPageContextProvider>,
    )

    await user.click(screen.getByRole('button', { name: 'select builtin tool' }))

    expect(screen.getByRole('status', { name: 'Selected item' })).toHaveTextContent(
      'builtinTool:builtin-1',
    )

    await user.click(screen.getByRole('button', { name: 'select plugin' }))

    expect(screen.getByRole('status', { name: 'Selected item' })).toHaveTextContent(
      'plugin:plugin-1',
    )
  })
})
