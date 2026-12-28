import type { ComponentProps } from 'react'
import type { EventEmitter, EventEmitterValue } from '@/context/event-emitter'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useEffect } from 'react'
import PromptEditor from '@/app/components/base/prompt-editor'
import {
  UPDATE_DATASETS_EVENT_EMITTER,
  UPDATE_HISTORY_EVENT_EMITTER,
} from '@/app/components/base/prompt-editor/constants'
import { PROMPT_EDITOR_UPDATE_VALUE_BY_EVENT_EMITTER } from '@/app/components/base/prompt-editor/plugins/update-block'
import { useEventEmitterContextContext } from '@/context/event-emitter'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'

const createCaptures = () => ({
  onEmitter: vi.fn<(eventEmitter: EventEmitter<EventEmitterValue> | null) => void>(),
  onEvent: vi.fn<(event: EventEmitterValue) => void>(),
})

type Captures = ReturnType<typeof createCaptures>

const EventSubscription = ({
  eventEmitter,
  onEvent,
}: {
  eventEmitter: EventEmitter<EventEmitterValue>
  onEvent: Captures['onEvent']
}) => {
  eventEmitter.useSubscription(onEvent)
  return null
}

const EventProbe = ({ onEmitter, onEvent }: Captures) => {
  const { eventEmitter } = useEventEmitterContextContext()

  useEffect(() => {
    onEmitter(eventEmitter)
  }, [eventEmitter, onEmitter])

  return (
    <>
      {eventEmitter && <EventSubscription eventEmitter={eventEmitter} onEvent={onEvent} />}
      <button type="button">outside</button>
    </>
  )
}

const PromptEditorHarness = ({
  captures,
  ...props
}: ComponentProps<typeof PromptEditor> & { captures: Captures }) => (
  <EventEmitterContextProvider>
    <EventProbe {...captures} />
    <PromptEditor {...props} />
  </EventEmitterContextProvider>
)

describe('Base Prompt Editor Flow', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  // Real prompt editor integration should emit block updates and transform editor updates into text output.
  describe('Editor Shell', () => {
    it('should render with the real editor, emit dataset/history events, and convert update events into text changes', async () => {
      const captures = createCaptures()
      const onChange = vi.fn()
      const onFocus = vi.fn()
      const onBlur = vi.fn()
      const user = userEvent.setup()

      const { rerender, container } = render(
        <PromptEditorHarness
          captures={captures}
          instanceId="editor-1"
          compact={true}
          className="editor-shell"
          placeholder="Type prompt"
          onChange={onChange}
          onFocus={onFocus}
          onBlur={onBlur}
          contextBlock={{
            show: false,
            datasets: [{ id: 'ds-1', name: 'Dataset One', type: 'dataset' }],
          }}
          historyBlock={{
            show: false,
            history: { user: 'user-role', assistant: 'assistant-role' },
          }}
        />,
      )

      expect(screen.getByText('Type prompt')).toBeInTheDocument()

      await waitFor(() => {
        expect(captures.onEmitter.mock.lastCall?.[0]).toBeTruthy()
      })

      const editable = container.querySelector('[contenteditable="true"]') as HTMLElement
      expect(editable).toBeInTheDocument()

      await user.click(editable)
      await waitFor(() => {
        expect(onFocus).toHaveBeenCalledTimes(1)
      })

      await user.click(screen.getByRole('button', { name: 'outside' }))
      await waitFor(() => {
        expect(onBlur).toHaveBeenCalledTimes(1)
      })

      act(() => {
        captures.onEmitter.mock.lastCall?.[0]?.emit({
          type: PROMPT_EDITOR_UPDATE_VALUE_BY_EVENT_EMITTER,
          instanceId: 'editor-1',
          payload: 'first line\nsecond line',
        })
      })

      await waitFor(() => {
        expect(onChange).toHaveBeenCalledWith('first line\nsecond line')
      })

      expect(captures.onEvent).toHaveBeenCalledWith({
        type: UPDATE_DATASETS_EVENT_EMITTER,
        payload: [{ id: 'ds-1', name: 'Dataset One', type: 'dataset' }],
      })
      expect(captures.onEvent).toHaveBeenCalledWith({
        type: UPDATE_HISTORY_EVENT_EMITTER,
        payload: { user: 'user-role', assistant: 'assistant-role' },
      })

      rerender(
        <PromptEditorHarness
          captures={captures}
          instanceId="editor-1"
          contextBlock={{
            show: false,
            datasets: [{ id: 'ds-2', name: 'Dataset Two', type: 'dataset' }],
          }}
          historyBlock={{
            show: false,
            history: { user: 'user-next', assistant: 'assistant-next' },
          }}
        />,
      )

      await waitFor(() => {
        expect(captures.onEvent).toHaveBeenCalledWith({
          type: UPDATE_DATASETS_EVENT_EMITTER,
          payload: [{ id: 'ds-2', name: 'Dataset Two', type: 'dataset' }],
        })
      })
      expect(captures.onEvent).toHaveBeenCalledWith({
        type: UPDATE_HISTORY_EVENT_EMITTER,
        payload: { user: 'user-next', assistant: 'assistant-next' },
      })
    })

    it('should display external updates while read-only', async () => {
      const captures = createCaptures()

      render(
        <PromptEditorHarness
          captures={captures}
          instanceId="editor-2"
          editable={false}
          placeholder="Read only prompt"
        />,
      )

      await waitFor(() => {
        expect(captures.onEmitter.mock.lastCall?.[0]).toBeTruthy()
      })

      act(() => {
        captures.onEmitter.mock.lastCall?.[0]?.emit({
          type: PROMPT_EDITOR_UPDATE_VALUE_BY_EVENT_EMITTER,
          instanceId: 'editor-2',
          payload: 'silent update',
        })
      })

      const editor = screen.getByRole('textbox')
      expect(editor).toHaveAttribute('contenteditable', 'false')
      expect(editor).toHaveAttribute('aria-readonly', 'true')
      expect(editor).toHaveTextContent('silent update')
    })
  })
})
