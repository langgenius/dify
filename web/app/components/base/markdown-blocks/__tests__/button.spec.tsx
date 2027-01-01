import type { ExtraProps } from 'streamdown'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { ChatContextProvider } from '@/app/components/base/chat/chat/context-provider'
import MarkdownButton from '../button'
import { getMarkdownButtonAppearance } from '../button-appearance'

type TestNode = NonNullable<ExtraProps['node']>

function createButtonNode(properties: TestNode['properties'], label?: string): TestNode {
  return {
    type: 'element',
    tagName: 'button',
    properties,
    children: label === undefined ? [] : [{ type: 'text', value: label }],
  }
}

describe('MarkdownButton (integration)', () => {
  const onSendSpy = vi.fn()

  beforeEach(() => {
    vi.clearAllMocks()
  })

  function renderWithCtx(node: TestNode) {
    return render(
      <ChatContextProvider onSend={onSendSpy}>
        <MarkdownButton node={node} />
      </ChatContextProvider>,
    )
  }

  it('renders a native link when the URL is valid', () => {
    const node = createButtonNode(
      { dataLink: 'https://example.com', dataMessage: 'Must not send' },
      'Go',
    )

    renderWithCtx(node)
    const link = screen.getByRole('link', { name: 'Go' })

    expect(link).toHaveAttribute('href', 'https://example.com')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    expect(onSendSpy).not.toHaveBeenCalled()
  })

  it('calls onSend when link is invalid but message exists', async () => {
    const user = userEvent.setup()

    const node = createButtonNode({ dataLink: 'not-a-url', dataMessage: 'hello!' }, 'Send')

    renderWithCtx(node)
    await user.click(screen.getByRole('button', { name: 'Send' }))

    expect(onSendSpy).toHaveBeenCalledTimes(1)
    expect(onSendSpy).toHaveBeenCalledWith('hello!')
  })

  it('does nothing when no link and no message', async () => {
    const user = userEvent.setup()

    const node = createButtonNode({}, 'Empty')
    renderWithCtx(node)
    await user.click(screen.getByRole('button', { name: 'Empty' }))

    expect(onSendSpy).not.toHaveBeenCalled()
  })

  it('calls onSend when message present and no link', async () => {
    const user = userEvent.setup()
    const node = createButtonNode({ dataMessage: 'msg-only' }, 'Msg')

    renderWithCtx(node)
    await user.click(screen.getByRole('button', { name: 'Msg' }))

    expect(onSendSpy).toHaveBeenCalledWith('msg-only')
  })

  it('applies a whitelisted data-tone on top of the variant', () => {
    renderWithCtx(createButtonNode({ dataVariant: 'ghost', dataTone: 'destructive' }, 'Remove'))

    expect(screen.getByRole('button', { name: 'Remove' })).toHaveClass(
      'text-components-button-destructive-ghost-text',
    )
  })

  it('renders a destructive secondary button when only data-tone is provided', () => {
    renderWithCtx(createButtonNode({ dataTone: 'destructive' }, 'Stop'))

    expect(screen.getByRole('button', { name: 'Stop' })).toHaveClass(
      'bg-components-button-destructive-secondary-bg',
    )
  })

  it('lets an explicit data-tone override the tone derived from the variant', () => {
    renderWithCtx(createButtonNode({ dataVariant: 'warning', dataTone: 'default' }, 'Warn'))

    const button = screen.getByRole('button', { name: 'Warn' })
    expect(button).not.toHaveClass('bg-components-button-destructive-primary-bg')
    expect(button).toHaveClass('bg-components-button-primary-bg')
  })

  it('ignores invalid data-tone values', () => {
    renderWithCtx(createButtonNode({ dataTone: 'warning' }, 'Invalid'))

    expect(screen.getByRole('button', { name: 'Invalid' })).not.toHaveClass(
      'bg-components-button-destructive-secondary-bg',
    )
  })
})

describe('getMarkdownButtonAppearance', () => {
  it.each([
    ['sm', 'sm'],
    ['md', 'md'],
    ['lg', 'lg'],
    ['small', 'sm'],
    ['medium', 'md'],
    ['large', 'lg'],
    ['unknown', undefined],
  ] as const)('maps data-size=%s to size=%s', (input, expected) => {
    expect(getMarkdownButtonAppearance('primary', input)).toEqual({
      variant: 'primary',
      size: expected,
    })
  })
})
