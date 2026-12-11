import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createRef } from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { createToolProvider } from '@/app/components/workflow/block-selector/__tests__/factories'
import { ToolTrigger } from '../tool-trigger'

describe('ToolTrigger', () => {
  it('names the trigger after the selected tool and renders its MCP identity', () => {
    render(
      <ToolTrigger
        open
        provider={createToolProvider({
          type: 'mcp',
          icon: { content: '🔗', background: '#ffead5' },
        })}
        value={{
          provider_name: 'provider-a',
          tool_name: 'Search Tool',
        }}
      />,
    )

    const trigger = screen.getByRole('button', { name: 'Search Tool' })
    expect(trigger.querySelector('.i-custom-vender-other-mcp')).toBeInTheDocument()
  })

  it('switches to the configure placeholder when requested', () => {
    render(<ToolTrigger open={false} isConfigure />)

    expect(screen.getByText('plugin.detailPanel.configureTool')).toBeInTheDocument()
  })

  it('forwards trigger attributes, events, and the anchor ref to the button', async () => {
    const user = userEvent.setup()
    const onClick = vi.fn()
    const ref = createRef<HTMLButtonElement>()

    render(
      <ToolTrigger
        ref={ref}
        open={false}
        aria-haspopup="dialog"
        aria-expanded={false}
        onClick={onClick}
      />,
    )

    const trigger = screen.getByRole('button', {
      name: 'plugin.detailPanel.toolSelector.placeholder',
    })
    expect(ref.current).toBe(trigger)
    expect(trigger).toHaveAttribute('aria-haspopup', 'dialog')
    expect(trigger).toHaveAttribute('aria-expanded', 'false')

    await user.click(trigger)
    expect(onClick).toHaveBeenCalledTimes(1)
  })
})
