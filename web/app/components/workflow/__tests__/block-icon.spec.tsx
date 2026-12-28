import { fireEvent, render } from '@testing-library/react'
import { API_PREFIX } from '@/config'
import BlockIcon from '../block-icon'
import { BlockEnum } from '../types'

describe('BlockIcon', () => {
  it('reserves the default MCP mark for a declared MCP provider with the link emoji', () => {
    const link = { content: '🔗', background: '#ffead5' }
    const { container, rerender } = render(
      <BlockIcon type={BlockEnum.Tool} toolProviderType="mcp" toolIcon={link} />,
    )
    const mcpMark = () => container.querySelector('.i-custom-vender-other-mcp')
    expect(mcpMark()).toHaveStyle({ color: '#000' })

    rerender(
      <BlockIcon
        type={BlockEnum.Tool}
        toolProviderType="mcp"
        toolIcon={{ ...link, background: '#35445A' }}
      />,
    )
    expect(mcpMark()).toHaveStyle({ color: '#fff' })

    rerender(<BlockIcon type={BlockEnum.Tool} toolProviderType="api" toolIcon={link} />)
    expect(mcpMark()).not.toBeInTheDocument()
    expect(container).toHaveTextContent('🔗')

    rerender(<BlockIcon type={BlockEnum.Tool} toolIcon={link} />)
    expect(mcpMark()).not.toBeInTheDocument()
    expect(container).toHaveTextContent('🔗')

    rerender(
      <BlockIcon
        type={BlockEnum.Tool}
        toolProviderType="mcp"
        toolIcon={{ ...link, content: '🌱' }}
      />,
    )
    expect(mcpMark()).not.toBeInTheDocument()
    expect(container).toHaveTextContent('🌱')
  })

  it('normalizes protected plugin icon urls for tool-like nodes', () => {
    const { container, rerender } = render(
      <BlockIcon
        type={BlockEnum.Tool}
        toolIcon="/foo/workspaces/current/plugin/icon/plugin-tool.png"
      />,
    )

    const image = container.querySelector('img')!
    expect(image).toHaveAttribute(
      'src',
      `${API_PREFIX}/workspaces/current/plugin/icon/plugin-tool.png`,
    )

    fireEvent.error(image)
    expect(container.querySelector('[data-category="tool"]')).toBeInTheDocument()

    rerender(<BlockIcon type={BlockEnum.Tool} toolIcon="/replacement.svg" />)
    expect(container.querySelector('img')).toHaveAttribute('src', '/replacement.svg')

    rerender(<BlockIcon type={BlockEnum.Tool} />)
    expect(container.querySelector('[data-category="tool"]')).toBeVisible()
    rerender(<BlockIcon type={BlockEnum.Tool} toolIcon={undefined} />)
    expect(container.querySelector('[data-category="tool"]')).toBeVisible()
  })
})
