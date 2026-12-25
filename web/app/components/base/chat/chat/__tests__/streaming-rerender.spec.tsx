import type { ComponentProps, ProfilerOnRenderCallback } from 'react'
import type { ChatItem } from '../../types'
import { act, render as renderWithoutRouter, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { memo, Profiler, useState } from 'react'
import MarkdownButton from '@/app/components/base/markdown-blocks/button'
import MarkdownLink from '@/app/components/base/markdown-blocks/link'
import ThinkBlock from '@/app/components/base/markdown-blocks/think-block'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createChatConfigFixture } from '@/test/fixtures/chat'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import Answer from '../answer'
import Operation from '../answer/operation'
import SuggestedQuestions from '../answer/suggested-questions'
import { ChatContext, useChatConfigContext, useChatContext } from '../context'
import { ChatContextProvider } from '../context-provider'
import Chat from '../index'
import Question from '../question'

const navigation = createTestNavigation({ url: '/apps/test-app', params: { appId: 'test-app' } })
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

const { contentSwitchRenderSpy } = vi.hoisted(() => ({
  contentSwitchRenderSpy: vi.fn(),
}))

// boundary: instrument Question renders by wrapping its non-memoized ContentSwitch child while keeping real rendering intact.
vi.mock('../content-switch', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../content-switch')>()
  const RealContentSwitch = actual.default
  return {
    default: (props: ComponentProps<typeof RealContentSwitch>) => {
      contentSwitchRenderSpy()
      return <RealContentSwitch {...props} />
    },
  }
})

const QUESTION_ICON = <span>You</span>
const ANSWER_ICON = <span>AI</span>

const createConversation = (turns = 10): ChatItem[] => {
  const items: ChatItem[] = []
  for (let i = 0; i < turns; i++) {
    items.push({
      id: `q-${i}`,
      isAnswer: false,
      content: `Question ${i}`,
      siblingCount: 1,
      siblingIndex: 0,
    })
    items.push({
      id: `a-${i}`,
      isAnswer: true,
      content: `Answer ${i}`,
      siblingCount: 1,
      siblingIndex: 0,
    })
  }
  return items
}

describe('Chat streaming re-render isolation', () => {
  beforeEach(() => {
    contentSwitchRenderSpy.mockReset()
  })

  it('causes 0 historical Question and Answer re-renders across streaming chunks in full Chat', () => {
    const { wrapper: QueryWrapper } = createConsoleQueryWrapper()
    const initialMessages = createConversation(10)
    const answerRenderCounts = new Map<string, number>()
    const renderMessageFooter = (item: ChatItem) => {
      answerRenderCounts.set(item.id, (answerRenderCounts.get(item.id) ?? 0) + 1)
      return <span data-testid={`footer-${item.id}`}>{item.id}</span>
    }
    const config = createChatConfigFixture({ supportFeedback: true })

    const StreamingHarness = ({
      messages,
      isResponding,
    }: {
      messages: ChatItem[]
      isResponding: boolean
    }) => (
      <Chat
        chatList={messages}
        isResponding={isResponding}
        config={config}
        questionIcon={QUESTION_ICON}
        answerIcon={ANSWER_ICON}
        onSend={() => {}}
        onRegenerate={() => {}}
        switchSibling={() => {}}
        onFeedback={async () => {}}
        renderMessageFooter={renderMessageFooter}
      />
    )

    const { rerender } = render(
      <StreamingHarness messages={initialMessages} isResponding={false} />,
      { wrapper: QueryWrapper },
    )

    // Initial mount renders all 10 Questions once (Answer runs twice on mount due to containerWidth measurement effect).
    expect(contentSwitchRenderSpy).toHaveBeenCalledTimes(10)
    for (let i = 0; i < 10; i++) expect(answerRenderCounts.get(`a-${i}`)).toBeGreaterThanOrEqual(1)

    // Reset counts before streaming begins on the trailing answer (a-9).
    contentSwitchRenderSpy.mockClear()
    answerRenderCounts.clear()

    const chunks = ['Chunk 1', 'Chunk 1 + 2', 'Chunk 1 + 2 + 3', 'Chunk 1 + 2 + 3 + 4', 'Final']
    let currentMessages = initialMessages
    for (const chunk of chunks) {
      currentMessages = [
        ...currentMessages.slice(0, -1),
        {
          ...currentMessages.at(-1)!,
          content: chunk,
        },
      ]
      rerender(<StreamingHarness messages={currentMessages} isResponding />)
    }

    // Historical Questions (q-0..q-9): 0 re-renders during all 5 streaming chunks.
    expect(contentSwitchRenderSpy).toHaveBeenCalledTimes(0)
    // Historical Answers (a-0..a-8): 0 re-renders during all 5 streaming chunks.
    for (let i = 0; i < 9; i++) expect(answerRenderCounts.get(`a-${i}`) ?? 0).toBe(0)
    // Only the trailing streaming Answer (a-9) re-renders (once per chunk).
    expect(answerRenderCounts.get('a-9')).toBe(chunks.length)
    expect(screen.getByTestId('footer-a-9')).toBeInTheDocument()
  })

  it('causes 0 historical re-renders even when tree helpers replace ancestor item references', () => {
    const { wrapper: QueryWrapper } = createConsoleQueryWrapper()
    const initialMessages = createConversation(10)
    const answerRenderCounts = new Map<string, number>()
    const renderMessageFooter = (item: ChatItem) => {
      answerRenderCounts.set(item.id, (answerRenderCounts.get(item.id) ?? 0) + 1)
      return <span>{item.id}</span>
    }

    const { rerender } = render(
      <Chat chatList={initialMessages} isResponding renderMessageFooter={renderMessageFooter} />,
      { wrapper: QueryWrapper },
    )

    contentSwitchRenderSpy.mockClear()
    answerRenderCounts.clear()

    // Simulate useChat / getThreadMessages replacing ancestor object wrappers (new `children` ref)
    // while keeping all visual fields identical on historical items.
    for (let step = 1; step <= 4; step++) {
      const nextMessages = initialMessages.map((item, idx) =>
        idx === initialMessages.length - 1
          ? { ...item, content: `Stream step ${step}` }
          : { ...item, children: [] },
      )
      rerender(
        <Chat chatList={nextMessages} isResponding renderMessageFooter={renderMessageFooter} />,
      )
    }

    expect(contentSwitchRenderSpy).toHaveBeenCalledTimes(0)
    for (let i = 0; i < 9; i++) expect(answerRenderCounts.get(`a-${i}`) ?? 0).toBe(0)
    expect(answerRenderCounts.get('a-9')).toBe(4)
  })

  it('isolates Profiler renders for historical Question, Answer, Operation, SuggestedQuestions, and markdown blocks', async () => {
    const user = userEvent.setup()
    const { wrapper: QueryWrapper } = createConsoleQueryWrapper()
    const baseMessages = createConversation(10)
    const openingItem: ChatItem = {
      id: 'opening',
      isAnswer: true,
      content: 'Welcome',
      isOpeningStatement: true,
      suggestedQuestions: ['How does Dify work?'],
    }
    const config = createChatConfigFixture({ supportFeedback: true })

    const profilerCounts = new Map<string, number>()
    const recordRender: ProfilerOnRenderCallback = (id) => {
      profilerCounts.set(id, (profilerCounts.get(id) ?? 0) + 1)
    }

    const StaticHistorySubtree = memo(() => (
      <>
        {baseMessages.slice(0, -1).map((item, idx) =>
          item.isAnswer ? (
            <Profiler key={item.id} id={`answer-${item.id}`} onRender={recordRender}>
              <Answer
                item={item}
                question={baseMessages[idx - 1]?.content ?? ''}
                index={idx}
                config={config}
              />
            </Profiler>
          ) : (
            <Profiler key={item.id} id={`question-${item.id}`} onRender={recordRender}>
              <Question item={item} theme={undefined} />
            </Profiler>
          ),
        )}
        <Profiler id="history-operation" onRender={recordRender}>
          <Operation
            item={baseMessages[1]!}
            question={baseMessages[0]!.content}
            index={1}
            maxSize={400}
            contentWidth={200}
            hasWorkflowProcess={false}
          />
        </Profiler>
        <Profiler id="history-suggested" onRender={recordRender}>
          <SuggestedQuestions item={openingItem} />
        </Profiler>
        <Profiler id="history-markdown-link" onRender={recordRender}>
          <MarkdownLink node={{ properties: { href: 'abbr:hello' }, children: [{ value: 'Hi' }] }}>
            Hi
          </MarkdownLink>
        </Profiler>
        <Profiler id="history-markdown-button" onRender={recordRender}>
          <MarkdownButton
            node={{
              type: 'element',
              tagName: 'button',
              properties: { dataMessage: 'hi' },
              children: [{ type: 'text', value: 'Go' }],
            }}
          />
        </Profiler>
        <Profiler id="history-think-block" onRender={recordRender}>
          <ThinkBlock data-think>Thought[ENDTHINKFLAG]</ThinkBlock>
        </Profiler>
      </>
    ))

    const ProviderHarness = () => {
      const [messages, setMessages] = useState(baseMessages)
      const [isResponding, setIsResponding] = useState(false)
      const lastIndex = messages.length - 1
      const lastAnswer = messages[lastIndex]!

      return (
        <>
          <button
            type="button"
            onClick={() => {
              setIsResponding(true)
              setMessages((prev) => [
                ...prev.slice(0, -1),
                { ...prev.at(-1)!, content: `${prev.at(-1)!.content} +token` },
              ])
            }}
          >
            Stream chunk
          </button>
          <ChatContextProvider
            chatList={messages}
            isResponding={isResponding}
            config={config}
            onSend={() => {}}
            onRegenerate={() => {}}
            onFeedback={async () => {}}
          >
            <StaticHistorySubtree />
            <Profiler id="streaming-answer" onRender={recordRender}>
              <Answer
                item={lastAnswer}
                question={messages[lastIndex - 1]?.content ?? ''}
                index={lastIndex}
                config={config}
                responding={isResponding}
              />
            </Profiler>
          </ChatContextProvider>
        </>
      )
    }

    render(<ProviderHarness />, { wrapper: QueryWrapper })
    await act(async () => {
      await vi.dynamicImportSettled()
    })

    // Initial mount completed for all profiled subtrees before streaming starts.
    expect(profilerCounts.get('streaming-answer')).toBeGreaterThanOrEqual(1)
    expect(profilerCounts.get('history-operation')).toBeGreaterThanOrEqual(1)
    expect(profilerCounts.get('history-suggested')).toBeGreaterThanOrEqual(1)
    expect(profilerCounts.get('history-markdown-link')).toBeGreaterThanOrEqual(1)
    expect(profilerCounts.get('history-markdown-button')).toBeGreaterThanOrEqual(1)
    expect(profilerCounts.get('history-think-block')).toBeGreaterThanOrEqual(1)

    profilerCounts.clear()

    // Chunk 1 flips isResponding false -> true (ThinkBlock may update once on transition).
    const triggerButton = screen.getByRole('button', { name: 'Stream chunk' })
    await user.click(triggerButton)
    expect(profilerCounts.get('history-think-block') ?? 0).toBeLessThanOrEqual(1)
    expect(profilerCounts.get('streaming-answer')).toBe(1)

    // Chunks 2..5 keep isResponding=true while mutating chatList: EVERY historical item including ThinkBlock has 0 re-renders.
    profilerCounts.clear()
    for (let i = 0; i < 4; i++) await user.click(triggerButton)

    for (let i = 0; i < 10; i++) expect(profilerCounts.get(`question-q-${i}`) ?? 0).toBe(0)
    for (let i = 0; i < 9; i++) expect(profilerCounts.get(`answer-a-${i}`) ?? 0).toBe(0)
    expect(profilerCounts.get('history-operation') ?? 0).toBe(0)
    expect(profilerCounts.get('history-suggested') ?? 0).toBe(0)
    expect(profilerCounts.get('history-markdown-link') ?? 0).toBe(0)
    expect(profilerCounts.get('history-markdown-button') ?? 0).toBe(0)
    expect(profilerCounts.get('history-think-block') ?? 0).toBe(0)
    expect(profilerCounts.get('streaming-answer')).toBe(4)
  })

  it('preserves useChatContext compatibility for both ChatContextProvider and direct ChatContext', () => {
    const ContextReader = () => {
      const { chatList, isResponding, readonly, onSend } = useChatContext()
      return (
        <div
          data-testid="ctx-summary"
          data-count={chatList.length}
          data-responding={String(isResponding)}
          data-readonly={String(readonly)}
          data-has-send={String(Boolean(onSend))}
        />
      )
    }

    const onSend = vi.fn()
    const { rerender } = render(
      <ChatContextProvider chatList={createConversation(1)} isResponding readonly onSend={onSend}>
        <ContextReader />
      </ChatContextProvider>,
    )

    const summary = screen.getByTestId('ctx-summary')
    expect(summary).toHaveAttribute('data-count', '2')
    expect(summary).toHaveAttribute('data-responding', 'true')
    expect(summary).toHaveAttribute('data-readonly', 'true')
    expect(summary).toHaveAttribute('data-has-send', 'true')

    rerender(
      <ChatContext value={{ chatList: createConversation(2), isResponding: false, onSend }}>
        <ContextReader />
      </ChatContext>,
    )

    expect(screen.getByTestId('ctx-summary')).toHaveAttribute('data-count', '4')
    expect(screen.getByTestId('ctx-summary')).toHaveAttribute('data-responding', 'false')
    expect(screen.getByTestId('ctx-summary')).toHaveAttribute('data-has-send', 'true')
  })

  it('updates Operation log visibility when canOpenLog predicate changes while staying truthy', () => {
    const { wrapper: QueryWrapper } = createConsoleQueryWrapper()
    const item: ChatItem = {
      id: 'a-1',
      isAnswer: true,
      content: 'Answer with log',
      workflow_run_id: 'run-1',
    }
    const config = createChatConfigFixture()
    const onOpenLog = vi.fn()

    const { rerender } = render(
      <ChatContextProvider
        chatList={[item]}
        config={config}
        onOpenLog={onOpenLog}
        canOpenLog={() => false}
      >
        <Operation
          item={item}
          question="Question"
          index={0}
          maxSize={400}
          contentWidth={200}
          hasWorkflowProcess={false}
        />
      </ChatContextProvider>,
      { wrapper: QueryWrapper },
    )

    expect(screen.queryByRole('button', { name: 'common.operation.log' })).not.toBeInTheDocument()

    rerender(
      <ChatContextProvider
        chatList={[item]}
        config={config}
        onOpenLog={onOpenLog}
        canOpenLog={(entry) => Boolean(entry.workflow_run_id)}
      >
        <Operation
          item={item}
          question="Question"
          index={0}
          maxSize={400}
          contentWidth={200}
          hasWorkflowProcess={false}
        />
      </ChatContextProvider>,
    )

    expect(screen.getByRole('button', { name: 'common.operation.log' })).toBeInTheDocument()
  })

  it('does not re-render ThinkBlock when ChatContext config updates while ChatRespondingContext is provided', () => {
    const profilerCounts = new Map<string, number>()
    const recordRender: ProfilerOnRenderCallback = (id) => {
      profilerCounts.set(id, (profilerCounts.get(id) ?? 0) + 1)
    }

    const StaticThink = memo(() => (
      <Profiler id="think-block" onRender={recordRender}>
        <ThinkBlock data-think>Thought[ENDTHINKFLAG]</ThinkBlock>
      </Profiler>
    ))

    const { rerender } = render(
      <ChatContextProvider
        chatList={[]}
        isResponding={false}
        config={createChatConfigFixture({ supportFeedback: false })}
      >
        <StaticThink />
      </ChatContextProvider>,
    )

    expect(profilerCounts.get('think-block')).toBeGreaterThanOrEqual(1)
    profilerCounts.clear()

    rerender(
      <ChatContextProvider
        chatList={[]}
        isResponding={false}
        config={createChatConfigFixture({ supportFeedback: true })}
      >
        <StaticThink />
      </ChatContextProvider>,
    )

    expect(profilerCounts.get('think-block') ?? 0).toBe(0)
  })

  it('does not bust ChatContext when questionIcon and answerIcon change on Chat', () => {
    const { wrapper: QueryWrapper } = createConsoleQueryWrapper()
    const messages = createConversation(1)
    const config = createChatConfigFixture({ supportFeedback: true })
    const configConsumerRenderSpy = vi.fn()

    const ConfigConsumer = memo(() => {
      const { readonly } = useChatConfigContext()
      configConsumerRenderSpy()
      return <span data-testid="config-consumer">{String(readonly)}</span>
    })
    const staticChatNode = <ConfigConsumer />

    const { rerender } = render(
      <Chat
        chatList={messages}
        isResponding={false}
        config={config}
        questionIcon={<span>You 1</span>}
        answerIcon={<span>AI 1</span>}
        chatNode={staticChatNode}
      />,
      { wrapper: QueryWrapper },
    )

    expect(configConsumerRenderSpy).toHaveBeenCalledTimes(1)
    configConsumerRenderSpy.mockClear()

    rerender(
      <Chat
        chatList={messages}
        isResponding={false}
        config={config}
        questionIcon={<span>You 2</span>}
        answerIcon={<span>AI 2</span>}
        chatNode={staticChatNode}
      />,
    )

    expect(configConsumerRenderSpy).toHaveBeenCalledTimes(0)
  })
})
