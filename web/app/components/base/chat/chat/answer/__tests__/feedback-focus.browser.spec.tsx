import type { ChatItem } from '../../../types'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { PromptMode } from '@/models/debug'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { ChatContextProvider } from '../../context-provider'
import Operation from '../operation'

const feedback = vi.hoisted(() => ({ onFeedback: vi.fn() }))

const item: ChatItem = { id: 'answer', content: 'An answer', isAnswer: true }

function FeedbackAnswer({ admin = false }: { admin?: boolean }) {
  return (
    <ChatContextProvider
      config={{
        opening_statement: '',
        pre_prompt: '',
        prompt_type: PromptMode.simple,
        user_input_form: [],
        more_like_this: { enabled: false },
        suggested_questions_after_answer: { enabled: false },
        speech_to_text: { enabled: false },
        text_to_speech: { enabled: false },
        retriever_resource: { enabled: false },
        sensitive_word_avoidance: { enabled: false },
        agent_mode: { enabled: false, tools: [] },
        dataset_configs: {
          retrieval_model: 'single',
          reranking_model: { reranking_provider_name: '', reranking_model_name: '' },
          top_k: 4,
          score_threshold_enabled: false,
          score_threshold: null,
          datasets: { datasets: [] },
        },
        supportFeedback: true,
        supportAnnotation: admin,
      }}
      onFeedback={feedback.onFeedback}
    >
      <button type="button">Before answer</button>
      <article aria-label="Answer" className="group relative m-10 h-32 w-96">
        <p>{item.content}</p>
        <Operation
          item={item}
          question="Question"
          index={0}
          maxSize={500}
          contentWidth={100}
          hasWorkflowProcess={false}
        />
      </article>
    </ChatContextProvider>
  )
}

async function assertExitAnimationPreservesDraft(close: 'cancel' | 'submit') {
  const settings = globalThis as typeof globalThis & { BASE_UI_ANIMATIONS_DISABLED: boolean }
  const animationsDisabled = settings.BASE_UI_ANIMATIONS_DISABLED
  settings.BASE_UI_ANIMATIONS_DISABLED = false
  await emulateReducedMotion(false)
  feedback.onFeedback.mockReset().mockResolvedValue(undefined)
  try {
    const screen = await render(<FeedbackAnswer />)
    await screen.getByRole('article', { name: 'Answer' }).hover()
    const trigger = screen.getByRole('button', {
      name: 'appLog.table.header.userRate: appLog.detail.operation.dislike',
    })
    await trigger.click()
    const dialog = screen.getByRole('dialog')
    const popup = dialog.element()
    const textbox = dialog.getByRole('textbox')
    await textbox.fill('Please explain the answer')
    await expect.poll(() => getComputedStyle(popup).opacity).toBe('1')
    const input = textbox.element() as HTMLTextAreaElement
    const exitFrame = new Promise<{ draft: string; opacity: number }>((resolve) => {
      const onTransition = (event: Event) => {
        if (event.target !== popup || (event as TransitionEvent).propertyName !== 'opacity') return
        popup.removeEventListener('transitionrun', onTransition)
        resolve({ draft: input.value, opacity: Number(getComputedStyle(popup).opacity) })
      }
      popup.addEventListener('transitionrun', onTransition)
    })

    await dialog.getByRole('button', { name: `common.operation.${close}` }).click()

    const closing = await exitFrame
    expect(closing.opacity).toBeGreaterThan(0)
    expect(closing.draft).toBe('Please explain the answer')
    popup.getAnimations().forEach((animation) => animation.finish())
    await expect.element(dialog).not.toBeInTheDocument()
    await expect.element(trigger).toHaveFocus()
    return { screen, trigger, dialog }
  } finally {
    settings.BASE_UI_ANIMATIONS_DISABLED = animationsDisabled
  }
}

// The exit transition is rendered by Chromium; the default test setup disables it.
it('preserves the feedback draft during the cancel exit animation and clears it on reopen', async () => {
  const { screen, trigger, dialog } = await assertExitAnimationPreservesDraft('cancel')
  await trigger.click()
  await expect.element(screen.getByRole('dialog').getByRole('textbox')).toHaveValue('')
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
})

it('preserves the feedback draft during the submit exit animation', async () => {
  await assertExitAnimationPreservesDraft('submit')
})

describe('Feedback dialog focus', () => {
  beforeEach(() => {
    feedback.onFeedback.mockReset().mockResolvedValue(undefined)
  })

  // Browser-owned contract: CSS hover visibility must not make the return target unfocusable.
  it('returns to the visible feedback button after Escape (admin: false)', async () => {
    const screen = await render(<FeedbackAnswer admin={false} />)
    const trigger = screen.getByRole('button', {
      name: 'appLog.table.header.userRate: appLog.detail.operation.dislike',
    })
    await screen.getByRole('button', { name: 'Before answer' }).click()
    await userEvent.keyboard('{Tab}{Tab}')
    await expect.element(trigger).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    const dialog = screen.getByRole('dialog')
    await expect.element(dialog).toBeVisible()
    await dialog.getByRole('textbox').hover()
    await userEvent.keyboard('{Escape}')

    await expect.element(dialog).not.toBeInTheDocument()
    await expect.element(trigger).toBeVisible()
    await expect.element(trigger).toHaveFocus()
    expect(trigger.element().checkVisibility({ checkOpacity: true })).toBe(true)
  })

  it('returns to the visible feedback button after submit (admin: true)', async () => {
    const screen = await render(<FeedbackAnswer admin />)
    const trigger = screen.getByRole('button', {
      name: 'appLog.table.header.adminRate: appLog.detail.operation.dislike',
    })
    await screen.getByRole('article', { name: 'Answer' }).hover()
    await trigger.click()
    const dialog = screen.getByRole('dialog')
    await expect.element(dialog).toBeVisible()
    await dialog.getByRole('textbox').hover()
    await dialog.getByRole('button', { name: 'common.operation.submit' }).click()

    await expect.element(dialog).not.toBeInTheDocument()
    await expect.element(trigger).toBeVisible()
    await expect.element(trigger).toHaveFocus()
    expect(trigger.element().checkVisibility({ checkOpacity: true })).toBe(true)
  })
})

describe('Operation action tooltips', () => {
  function useTooltipClock() {
    onTestFinished(() => void vi.useRealTimers())
    vi.useFakeTimers({
      shouldAdvanceTime: true,
      toFake: ['setTimeout', 'clearTimeout'],
    })
    return () => vi.advanceTimersByTimeAsync(600)
  }

  it('shows tooltips on hover for user like, dislike, and regenerate actions', async () => {
    const advanceTooltipDelay = useTooltipClock()
    const screen = await render(<FeedbackAnswer />)
    const article = screen.getByRole('article', { name: 'Answer' })
    await article.hover()

    await screen
      .getByRole('button', { name: 'appLog.table.header.userRate: appLog.detail.operation.like' })
      .hover()
    await advanceTooltipDelay()
    await expect.element(screen.getByText('appLog.detail.operation.like')).toBeVisible()

    await screen
      .getByRole('button', {
        name: 'appLog.table.header.userRate: appLog.detail.operation.dislike',
      })
      .hover()
    await advanceTooltipDelay()
    await expect.element(screen.getByText('appLog.detail.operation.dislike')).toBeVisible()

    await screen.getByRole('button', { name: 'common.operation.regenerate' }).hover()
    await advanceTooltipDelay()
    await expect.element(screen.getByText('common.operation.regenerate')).toBeVisible()
  })

  it('shows distinct tooltips on hover for unrated admin like and dislike actions', async () => {
    const advanceTooltipDelay = useTooltipClock()
    const screen = await render(<FeedbackAnswer admin />)
    await screen.getByRole('article', { name: 'Answer' }).hover()

    await screen
      .getByRole('button', {
        name: 'appLog.table.header.adminRate: appLog.detail.operation.like',
      })
      .hover()
    await advanceTooltipDelay()
    await expect
      .element(screen.getByText('appLog.table.header.adminRate: appLog.detail.operation.like'))
      .toBeVisible()

    await screen
      .getByRole('button', {
        name: 'appLog.table.header.adminRate: appLog.detail.operation.dislike',
      })
      .hover()
    await advanceTooltipDelay()
    await expect
      .element(screen.getByText('appLog.table.header.adminRate: appLog.detail.operation.dislike'))
      .toBeVisible()
  })
})
