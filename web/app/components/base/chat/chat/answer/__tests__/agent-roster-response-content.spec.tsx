import type { ChatItem } from '../../../types'
import type { CitationItem } from '../../type'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { vi } from 'vite-plus/test'
import { AgentRosterResponseContent } from '../agent-roster-response-content'

vi.mock('react-i18next', async () => {
  const actual = await vi.importActual<typeof import('react-i18next')>('react-i18next')
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  return {
    ...actual,
    ...createReactI18nextMock({
      'agentV2.agentDetail.configure.answer.thinking': 'Thinking',
      'agentV2.agentDetail.configure.answer.duration.minute': '{{count}}m',
      'agentV2.agentDetail.configure.answer.duration.second': '{{count}}s',
      'agentV2.agentDetail.configure.answer.activity.ranCommands': 'Ran commands',
      'agentV2.agentDetail.configure.answer.activity.runningCommands': 'Running commands',
    }),
  }
})

const thinkingOnlyThought = {
  id: 'thought-thinking-only',
  thought: 'internal thought should not render',
  tool: '',
  tool_input: '',
  observation: '',
  message_id: 'answer-thinking-only',
  conversation_id: 'conversation-thinking-only',
  position: 1,
}

const thinkingOnlyItem = {
  id: 'answer-thinking-only',
  content: '',
  isAnswer: true,
  agent_response_parts: [{ type: 'thought', thought: thinkingOnlyThought }],
} satisfies ChatItem

describe('AgentRosterResponseContent', () => {
  it('shows trimmed plain-text thoughts in collapsed history activity only when enabled', async () => {
    const user = userEvent.setup()
    const thought = {
      ...thinkingOnlyItem.agent_response_parts[0]!.thought,
      thought: ' \n<think>First</think>\n**Second** &amp;\n ',
    }
    const item: ChatItem = {
      ...thinkingOnlyItem,
      agent_response_parts: undefined,
      agent_thoughts: [thought],
    }
    const { rerender } = render(<AgentRosterResponseContent item={item} />)
    expect(screen.queryByRole('button', { name: 'Thinking' })).not.toBeInTheDocument()

    rerender(<AgentRosterResponseContent item={item} showThoughts />)
    const toggle = screen.getByRole('button', { name: 'Thinking' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await user.click(toggle)
    const text = screen.getByText('<think>First</think> **Second** &amp;')
    expect(text.textContent).toBe('<think>First</think>\n**Second** &amp;')
    expect(text.children).toHaveLength(0)
  })

  it('collapses enabled live thoughts once they become history', async () => {
    const user = userEvent.setup()
    const { rerender } = render(
      <AgentRosterResponseContent item={thinkingOnlyItem} responding showThoughts />,
    )
    expect(screen.getByText('internal thought should not render')).toBeVisible()
    rerender(
      <AgentRosterResponseContent
        item={{
          ...thinkingOnlyItem,
          agent_response_parts: undefined,
          agent_thoughts: [thinkingOnlyItem.agent_response_parts[0]!.thought],
        }}
        showThoughts
      />,
    )
    expect(screen.getByRole('button', { name: 'Thinking' })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
    await user.click(screen.getByRole('button', { name: 'Thinking' }))
    expect(await screen.findByText('internal thought should not render')).toBeVisible()
  })

  it('should stream pure thoughts and preserve manual collapse until history replaces the stream', async () => {
    const user = userEvent.setup()
    const { rerender } = render(
      <AgentRosterResponseContent item={thinkingOnlyItem} responding showThoughts />,
    )
    expect(await screen.findByText('internal thought should not render')).toBeInTheDocument()
    const toggle = screen.getByRole('button', { name: /Thinking/ })
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    await user.click(toggle)

    const updatedThought = {
      ...thinkingOnlyThought,
      thought: 'Updated thought',
    }
    const updatedItem = {
      ...thinkingOnlyItem,
      agent_response_parts: [
        { type: 'thought', thought: updatedThought },
        { type: 'message', content: 'Final streamed answer' },
      ],
    } satisfies ChatItem
    rerender(<AgentRosterResponseContent item={updatedItem} responding showThoughts />)
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('Updated thought')).not.toBeInTheDocument()
    await user.click(toggle)
    expect(await screen.findByText('Updated thought')).toBeInTheDocument()
    expect(screen.getByText('Final streamed answer')).toBeInTheDocument()

    rerender(<AgentRosterResponseContent item={updatedItem} responding={false} showThoughts />)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    rerender(
      <AgentRosterResponseContent
        item={{ ...updatedItem, agent_response_parts: undefined, agent_thoughts: [updatedThought] }}
        content="Final streamed answer"
        showThoughts
      />,
    )
    expect(screen.getByRole('button', { name: 'Thinking' })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
    expect(screen.queryByText('Updated thought')).not.toBeInTheDocument()
    expect(screen.getByText('Final streamed answer')).toBeInTheDocument()
  })

  it('should omit empty historical thoughts even when enabled', () => {
    render(
      <AgentRosterResponseContent
        item={{
          ...thinkingOnlyItem,
          agent_response_parts: undefined,
          agent_thoughts: [{ ...thinkingOnlyThought, thought: ' \n ' }],
        }}
        showThoughts
      />,
    )
    expect(screen.queryByRole('button', { name: /Thinking/ })).not.toBeInTheDocument()
  })

  it('should keep annotations in place of process and answer content', async () => {
    render(
      <AgentRosterResponseContent
        item={{
          ...thinkingOnlyItem,
          annotation: {
            id: 'annotation-1',
            authorName: 'Reviewer',
            logAnnotation: {
              id: 'annotation-1',
              created_at: 0,
              content: '**Reviewed answer**',
              account: { id: 'reviewer', name: 'Reviewer', email: 'reviewer@example.com' },
            },
          },
        }}
        content="Original answer"
        showThoughts
      />,
    )
    expect(await screen.findByText('Reviewed answer')).toBeInTheDocument()
    expect(screen.queryByText('Original answer')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Thinking/ })).not.toBeInTheDocument()
  })

  it('renders a verified receipt as a working in-answer link, but not a forged receipt', async () => {
    const user = userEvent.setup()
    const receiptId = `kfs_${'a'.repeat(32)}`
    const forgedId = `kfs_${'b'.repeat(32)}`
    const source: CitationItem = {
      content: 'Evidence',
      data_source_type: 'knowledge_fs',
      dataset_id: 'space',
      dataset_name: 'Docs',
      document_id: 'doc',
      document_name: 'Manual',
      segment_id: 'node',
      index_node_hash: 'hash',
      hit_count: 0,
      score: 0,
      word_count: 1,
      segment_position: 1,
      knowledge_fs_citation: {
        id: receiptId,
        control_space_id: '00000000-0000-4000-8000-000000000001',
        space_name: 'Docs',
        node_id: 'node',
        document_asset_id: 'doc',
        artifact_hash: 'hash',
      },
    }
    const item: ChatItem = {
      id: 'answer-citation',
      isAnswer: true,
      citation: [source],
      content: `[Manual](kfs://${receiptId}) [Unverified](kfs://${forgedId})`,
    }
    render(
      <div className="chat-answer-container">
        <AgentRosterResponseContent item={item} content={item.content} />
        <span id={receiptId} data-testid="receipt-target" />
      </div>,
    )
    const target = screen.getByTestId('receipt-target')
    const scroll = vi.fn()
    target.scrollIntoView = scroll
    const link = await screen.findByRole('link', { name: 'Manual' })
    expect(link).toHaveAttribute('href', `#${receiptId}`)
    expect(link).not.toHaveAttribute('target', '_blank')
    await user.click(link)
    expect(scroll).toHaveBeenCalledWith({ behavior: 'smooth' })
    expect(screen.getByText('Unverified')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Unverified' })).not.toBeInTheDocument()
  })

  it('should keep the live thinking status before visible activity arrives', () => {
    render(<AgentRosterResponseContent item={thinkingOnlyItem} responding />)

    expect(screen.getByRole('button', { name: /Thinking/ })).toHaveAttribute(
      'aria-expanded',
      'true',
    )
    expect(screen.queryByText('internal thought should not render')).not.toBeInTheDocument()
  })

  it('should keep a stopped thinking status without exposing internal thought', () => {
    render(<AgentRosterResponseContent item={thinkingOnlyItem} responding={false} />)

    expect(screen.getByRole('button', { name: 'Thinking' })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
    expect(screen.queryByText('internal thought should not render')).not.toBeInTheDocument()
  })

  it('should render historical agent thought answer as markdown instead of thought process', async () => {
    const user = userEvent.setup()
    const item = {
      id: 'answer-history',
      content: '',
      isAnswer: true,
      agent_thoughts: [
        {
          id: 'thought-with-answer',
          thought: 'internal thought should not render',
          answer: '**history answer**',
          tool: '',
          tool_input: '',
          observation: '',
          message_id: 'answer-history',
          conversation_id: 'conversation-history',
          position: 1,
        },
      ],
    } satisfies ChatItem

    render(<AgentRosterResponseContent item={item} />)

    const processToggle = screen.getByRole('button', { name: 'Thinking' })
    expect(processToggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('history answer')).not.toBeInTheDocument()

    await user.click(processToggle)

    expect(processToggle).toHaveAttribute('aria-expanded', 'true')
    expect(await screen.findByText('history answer')).toBeInTheDocument()

    expect(screen.queryByText('internal thought should not render')).not.toBeInTheDocument()
  })

  it('should preserve historical answer whitespace when rendering markdown', async () => {
    const user = userEvent.setup()
    const item = {
      id: 'answer-history-code',
      content: '',
      isAnswer: true,
      agent_thoughts: [
        {
          id: 'thought-history-code',
          thought: 'internal thought should not render',
          answer: '    const answer = 42',
          tool: '',
          tool_input: '',
          observation: '',
          message_id: 'answer-history-code',
          conversation_id: 'conversation-history-code',
          position: 1,
        },
      ],
    } satisfies ChatItem

    render(<AgentRosterResponseContent item={item} />)
    await user.click(screen.getByRole('button', { name: 'Thinking' }))

    await waitFor(
      () => {
        expect(screen.getByText('const answer = 42').tagName).toBe('CODE')
      },
      { timeout: 5000 },
    )
  })

  it.each([false, true])(
    'should keep the interleaved live timeline with showThoughts=%s',
    async (showThoughts) => {
      const user = userEvent.setup()
      const item = {
        id: 'answer-1',
        content: 'first answer second answer',
        isAnswer: true,
        agent_response_parts: [
          {
            type: 'thought',
            thought: {
              id: 'thought-1',
              thought: 'raw first thought',
              tool: 'load_tools',
              tool_input: '',
              tool_labels: {
                load_tools: {
                  en_US: 'Loaded tools',
                  zh_Hans: '已加载工具',
                },
                shell_run: {
                  en_US: 'Ran commands',
                  zh_Hans: '运行了命令',
                },
              },
              observation: '',
              message_id: 'answer-1',
              conversation_id: 'conversation-1',
              position: 1,
            },
          },
          {
            type: 'message',
            content: 'first answer',
          },
          {
            type: 'thought',
            thought: {
              id: 'thought-2',
              thought: 'raw second thought',
              tool: 'shell_run',
              tool_input: '',
              tool_labels: {
                load_tools: {
                  en_US: 'Loaded tools',
                  zh_Hans: '已加载工具',
                },
                shell_run: {
                  en_US: 'Ran commands',
                  zh_Hans: '运行了命令',
                },
              },
              observation: '',
              message_id: 'answer-1',
              conversation_id: 'conversation-1',
              position: 2,
            },
          },
          {
            type: 'message',
            content: 'second answer',
          },
        ],
      } satisfies ChatItem

      render(<AgentRosterResponseContent item={item} responding showThoughts={showThoughts} />)

      const processToggle = screen.getByRole('button', { name: /Thinking/ })
      expect(processToggle).toHaveAttribute('aria-expanded', 'true')

      await waitFor(() => {
        expect(screen.getByTestId('agent-roster-response-content')).toHaveTextContent(
          'second answer',
        )
      })

      const content = screen.getByTestId('agent-roster-response-content').textContent ?? ''
      expect(content.indexOf('Loaded tools')).toBeLessThan(content.indexOf('first answer'))
      expect(content.indexOf('first answer')).toBeLessThan(content.indexOf('Ran commands'))
      expect(content.indexOf('Ran commands')).toBeLessThan(content.indexOf('second answer'))
      if (showThoughts) {
        expect(screen.getByText('raw first thought')).toBeInTheDocument()
        expect(screen.getByText('raw second thought')).toBeInTheDocument()
        expect(content.indexOf('raw first thought')).toBeLessThan(content.indexOf('Loaded tools'))
        expect(content.indexOf('first answer')).toBeLessThan(content.indexOf('raw second thought'))
        expect(content.indexOf('raw second thought')).toBeLessThan(content.indexOf('Ran commands'))
      } else {
        expect(screen.queryByText('raw first thought')).not.toBeInTheDocument()
        expect(screen.queryByText('raw second thought')).not.toBeInTheDocument()
      }

      await user.click(processToggle)

      expect(processToggle).toHaveAttribute('aria-expanded', 'false')
      expect(screen.queryByText('Loaded tools')).not.toBeInTheDocument()
    },
  )

  it('should keep one collapsible thinking timeline while response parts interleave', async () => {
    const user = userEvent.setup()
    const item = {
      id: 'answer-1',
      content: 'first answer second answer',
      isAnswer: true,
      agent_response_parts: [
        {
          type: 'thought',
          thought: {
            id: 'thought-1',
            thought: 'raw first thought',
            tool: 'load_tools',
            tool_input: '',
            tool_labels: {
              load_tools: {
                en_US: 'Loaded tools',
                zh_Hans: '已加载工具',
              },
              shell_run: {
                en_US: 'Ran commands',
                zh_Hans: '运行了命令',
              },
            },
            observation: '',
            message_id: 'answer-1',
            conversation_id: 'conversation-1',
            position: 1,
          },
        },
        {
          type: 'message',
          content: 'first answer',
        },
        {
          type: 'thought',
          thought: {
            id: 'thought-2',
            thought: 'raw second thought',
            tool: 'shell_run',
            tool_input: '',
            tool_labels: {
              load_tools: {
                en_US: 'Loaded tools',
                zh_Hans: '已加载工具',
              },
              shell_run: {
                en_US: 'Ran commands',
                zh_Hans: '运行了命令',
              },
            },
            observation: '',
            message_id: 'answer-1',
            conversation_id: 'conversation-1',
            position: 2,
          },
        },
        {
          type: 'message',
          content: 'second answer',
        },
      ],
    } satisfies ChatItem

    render(<AgentRosterResponseContent item={item} responding />)

    const processToggle = screen.getByRole('button', { name: /Thinking/ })
    expect(processToggle).toHaveAttribute('aria-expanded', 'true')

    await waitFor(() => {
      expect(screen.getByTestId('agent-roster-response-content')).toHaveTextContent('second answer')
    })

    expect(screen.getByText('Loaded tools')).toBeInTheDocument()
    expect(screen.getByText('first answer')).toBeInTheDocument()
    expect(screen.getByText('Ran commands')).toBeInTheDocument()
    const content = screen.getByTestId('agent-roster-response-content').textContent ?? ''
    expect(content.indexOf('Loaded tools')).toBeLessThan(content.indexOf('first answer'))
    expect(content.indexOf('first answer')).toBeLessThan(content.indexOf('Ran commands'))
    expect(content.indexOf('Ran commands')).toBeLessThan(content.indexOf('second answer'))
    expect(screen.queryByText('raw first thought')).not.toBeInTheDocument()
    expect(screen.queryByText('raw second thought')).not.toBeInTheDocument()

    await user.click(processToggle)

    expect(processToggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('Loaded tools')).not.toBeInTheDocument()
  })

  it('should keep activity labels stable when their details are expanded', async () => {
    const user = userEvent.setup()
    const item = {
      id: 'answer-expanded-thought',
      content: '',
      isAnswer: true,
      agent_thoughts: [
        {
          id: 'thought-expanded',
          thought: '',
          tool: 'shell_run',
          tool_input: '{"command":"ls"}',
          tool_labels: {
            shell_run: {
              en_US: 'Ran commands',
              zh_Hans: '运行了命令',
            },
          },
          observation: 'README.md',
          message_id: 'answer-expanded-thought',
          conversation_id: 'conversation-expanded-thought',
          position: 1,
        },
      ],
    } satisfies ChatItem

    render(<AgentRosterResponseContent item={item} />)

    await user.click(screen.getByRole('button', { name: 'Thinking' }))

    const activityToggle = screen.getByRole('button', { name: 'Ran commands' })
    expect(activityToggle).toHaveAttribute('aria-expanded', 'false')

    await user.click(activityToggle)

    expect(activityToggle).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('button', { name: 'Ran commands' })).toBe(activityToggle)
    expect(screen.getByText('{"command":"ls"}')).toBeInTheDocument()
  })

  it('should use the shell activity fallback only when no descriptive label is available', async () => {
    const user = userEvent.setup()
    const item = {
      id: 'answer-shell-labels',
      content: '',
      isAnswer: true,
      agent_thoughts: [
        {
          id: 'thought-shell-fallback',
          thought: '',
          tool: 'shell_run',
          tool_input: 'pwd',
          observation: '/workspace',
          message_id: 'answer-shell-labels',
          conversation_id: 'conversation-shell-labels',
          position: 1,
        },
        {
          id: 'thought-shell-described',
          thought: '',
          tool: 'shell_run',
          tool_input: 'mkdir skill',
          tool_labels: {
            shell_run: {
              en_US: 'Scaffold skill directory',
              zh_Hans: '创建技能目录',
            },
          },
          observation: '',
          message_id: 'answer-shell-labels',
          conversation_id: 'conversation-shell-labels',
          position: 2,
        },
      ],
    } satisfies ChatItem

    render(<AgentRosterResponseContent item={item} />)

    await user.click(screen.getByRole('button', { name: 'Thinking' }))

    expect(screen.getByText('Ran commands')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Scaffold skill directory' })).toBeInTheDocument()
  })

  it('should describe an unfinished shell run as running commands', () => {
    const item = {
      id: 'answer-running-shell',
      content: '',
      isAnswer: true,
      agent_response_parts: [
        {
          type: 'thought',
          thought: {
            id: 'thought-running-shell',
            thought: '',
            tool: 'shell_run',
            tool_input: 'pnpm test',
            observation: '',
            message_id: 'answer-running-shell',
            conversation_id: 'conversation-running-shell',
            position: 1,
          },
        },
      ],
    } satisfies ChatItem

    render(<AgentRosterResponseContent item={item} responding />)

    expect(screen.getByRole('button', { name: 'Running commands' })).toBeInTheDocument()
  })

  it('should keep the live activity disclosure open when public messages arrive and completion starts', () => {
    const thought = {
      id: 'thought-transition',
      thought: 'raw thinking',
      tool: 'shell_run',
      tool_input: '{"command":"ls"}',
      tool_labels: {
        shell_run: {
          en_US: 'Ran commands',
          zh_Hans: '运行了命令',
        },
      },
      observation: 'README.md',
      message_id: 'answer-transition',
      conversation_id: 'conversation-transition',
      position: 1,
    }
    const item = {
      id: 'answer-transition',
      content: '',
      isAnswer: true,
      agent_response_parts: [
        {
          type: 'thought',
          thought,
        },
      ],
    } satisfies ChatItem

    const { rerender } = render(<AgentRosterResponseContent item={item} responding />)

    expect(screen.getByRole('button', { name: /Thinking/ })).toHaveAttribute(
      'aria-expanded',
      'true',
    )

    const itemWithMessage = {
      ...item,
      agent_response_parts: [
        ...item.agent_response_parts,
        {
          type: 'message',
          content: 'public answer',
        },
      ],
    } satisfies ChatItem

    rerender(<AgentRosterResponseContent item={itemWithMessage} responding />)

    expect(screen.getByRole('button', { name: /Thinking/ })).toHaveAttribute(
      'aria-expanded',
      'true',
    )
    expect(screen.getByText('public answer')).toBeInTheDocument()

    rerender(<AgentRosterResponseContent item={itemWithMessage} responding={false} />)

    expect(screen.getByRole('button', { name: /Thinking/ })).toHaveAttribute(
      'aria-expanded',
      'true',
    )

    rerender(
      <AgentRosterResponseContent
        item={{
          ...item,
          content: 'final answer',
          agent_response_parts: undefined,
          agent_thoughts: [thought],
        }}
        content="final answer"
        responding={false}
      />,
    )

    expect(screen.getByRole('button', { name: 'Thinking' })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
    expect(screen.getByText('final answer')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Ran commands' })).not.toBeInTheDocument()
  })

  it('should preserve a manual live activity collapse as new events arrive', async () => {
    const user = userEvent.setup()
    const item = {
      id: 'answer-manual-collapse',
      content: '',
      isAnswer: true,
      agent_response_parts: [
        {
          type: 'thought',
          thought: {
            id: 'thought-manual-collapse',
            thought: '',
            tool: 'shell_run',
            tool_input: 'pwd',
            observation: '/workspace',
            message_id: 'answer-manual-collapse',
            conversation_id: 'conversation-manual-collapse',
            position: 1,
          },
        },
      ],
    } satisfies ChatItem

    const { rerender } = render(<AgentRosterResponseContent item={item} responding />)
    const processToggle = screen.getByRole('button', { name: /Thinking/ })

    await user.click(processToggle)
    expect(processToggle).toHaveAttribute('aria-expanded', 'false')

    rerender(
      <AgentRosterResponseContent
        item={{
          ...item,
          agent_response_parts: [
            ...item.agent_response_parts,
            { type: 'message', content: 'new progress update' },
          ],
        }}
        responding
      />,
    )

    expect(screen.getByRole('button', { name: /Thinking/ })).toHaveAttribute(
      'aria-expanded',
      'false',
    )
    expect(screen.queryByText('new progress update')).not.toBeInTheDocument()
  })

  it.each([false, true])(
    'should preserve historical answers and tools with showThoughts=%s',
    async (showThoughts) => {
      const user = userEvent.setup()
      const item = {
        id: 'answer-history-with-activity',
        content: 'final answer',
        isAnswer: true,
        agent_thoughts: [
          {
            id: 'thought-history-with-activity',
            thought: 'internal thought should not render',
            answer: 'public progress update',
            tool: 'shell_run',
            tool_input: 'pwd',
            observation: '/workspace',
            message_id: 'answer-history-with-activity',
            conversation_id: 'conversation-history-with-activity',
            position: 1,
          },
        ],
      } satisfies ChatItem

      render(
        <AgentRosterResponseContent
          item={item}
          content={item.content}
          showThoughts={showThoughts}
        />,
      )

      await user.click(screen.getByRole('button', { name: 'Thinking' }))

      expect(screen.getByText('public progress update')).toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: 'Ran commands' }))
      expect(screen.getByText('pwd')).toBeInTheDocument()
      expect(screen.getByText('/workspace')).toBeInTheDocument()
      expect(screen.getByText('final answer')).toBeInTheDocument()
      if (showThoughts)
        expect(await screen.findByText('internal thought should not render')).toBeInTheDocument()
      else expect(screen.queryByText('internal thought should not render')).not.toBeInTheDocument()
    },
  )

  it('should keep a historical answer and its activity in the same process entry', async () => {
    const user = userEvent.setup()
    const item = {
      id: 'answer-history-with-activity',
      content: 'final answer',
      isAnswer: true,
      agent_thoughts: [
        {
          id: 'thought-history-with-activity',
          thought: 'internal thought should not render',
          answer: 'public progress update',
          tool: 'shell_run',
          tool_input: 'pwd',
          observation: '/workspace',
          message_id: 'answer-history-with-activity',
          conversation_id: 'conversation-history-with-activity',
          position: 1,
        },
      ],
    } satisfies ChatItem

    render(<AgentRosterResponseContent item={item} content={item.content} />)

    await user.click(screen.getByRole('button', { name: 'Thinking' }))

    expect(screen.getByText('public progress update')).toBeInTheDocument()
    expect(screen.getByText('Ran commands')).toBeInTheDocument()
    expect(screen.getByText('final answer')).toBeInTheDocument()
    expect(screen.queryByText('internal thought should not render')).not.toBeInTheDocument()
  })

  it('should render a live message directly when there is no activity', () => {
    const item = {
      id: 'answer-live-message-only',
      content: '',
      isAnswer: true,
      agent_response_parts: [{ type: 'message', content: 'direct answer' }],
    } satisfies ChatItem

    render(<AgentRosterResponseContent item={item} responding />)

    expect(screen.queryByRole('button', { name: /Thinking/ })).not.toBeInTheDocument()
    expect(screen.getByText('direct answer')).toBeInTheDocument()
  })

  it('should omit the activity disclosure for a completed response without activity', () => {
    const item = {
      id: 'answer-without-activity',
      content: 'final answer',
      isAnswer: true,
    } satisfies ChatItem

    render(<AgentRosterResponseContent item={item} content={item.content} />)

    expect(screen.queryByRole('button', { name: /Thinking/ })).not.toBeInTheDocument()
    expect(screen.getByText('final answer')).toBeInTheDocument()
  })

  it('should keep the completed thinking label and render the final answer outside it', async () => {
    const user = userEvent.setup()
    const item = {
      id: 'answer-complete',
      content: 'final answer',
      isAnswer: true,
      more: {
        time: '',
        tokens: 0,
        latency: 66,
      },
      agent_thoughts: [
        {
          id: 'thought-complete',
          thought: 'raw process detail',
          tool: 'shell_run',
          tool_input: '{"command":"ls"}',
          tool_labels: {
            shell_run: {
              en_US: 'Ran commands',
              zh_Hans: '运行了命令',
            },
          },
          observation: 'README.md',
          message_id: 'answer-complete',
          conversation_id: 'conversation-complete',
          position: 1,
        },
      ],
    } satisfies ChatItem

    render(<AgentRosterResponseContent item={item} content={item.content} />)

    const processToggle = screen.getByRole('button', {
      name: 'Thinking · 1m6s',
    })
    expect(processToggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('raw process detail')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Ran commands' })).not.toBeInTheDocument()
    expect(screen.getByText('final answer')).toBeInTheDocument()

    await user.click(processToggle)

    expect(processToggle).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('Ran commands')).toBeInTheDocument()
    expect(screen.getByText('final answer')).toBeInTheDocument()
  })
})
