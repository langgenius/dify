import type { DemoUserId } from '../demo-users'
import type { CursorAnchor } from '../playback-script'
import { useDirection } from '@langgenius/dify-ui/direction-provider'
import {
  createPopoverHandle,
  Popover,
  PopoverPopup,
  PopoverPortal,
  PopoverPositioner,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useStore, useStoreApi, useViewport } from 'reactflow'
import { isFinished, isPlaying } from '@/app/components/base/timeline/timeline'
import { useTimeline, useTimelineWrite } from '@/app/components/base/timeline/use-timeline'
import { CollaboratorCursor } from '@/app/components/workflow/collaboration/components/collaborator-cursor'
import { NodeEditorAvatars } from '@/app/components/workflow/collaboration/components/node-editors'
import {
  CommentComposerActions,
  CommentComposerField,
  CommentComposerFrame,
} from '@/app/components/workflow/comment/comment-composer'
import { CommentMarker } from '@/app/components/workflow/comment/comment-marker'
import {
  commentDraftPlacement,
  commentThreadPlacement,
  getCommentPopupBounds,
} from '@/app/components/workflow/comment/popup-placement'
import {
  CommentMessage,
  CommentReplyBar,
  CommentThreadItem,
  CommentThreadList,
  CommentThreadPopup,
} from '@/app/components/workflow/comment/thread-view'
import { demoNodePositions } from '../demo-graph'
import { demoUsers } from '../demo-users'
import {
  cursorAt,
  demoCommentPosition,
  demoMessages,
  markerAt,
  replyAuthorAt,
  samViewingAt,
  typedLengthAt,
  typingMessageAt,
  visibleMessagesAt,
} from '../playback-script'
import { useMessageContent } from '../use-message-content'

type Point = { x: number; y: number }
type Box = { left: number; top: number; height: number }

const mentionNames = Object.values(demoUsers).map(({ name }) => name)

/** The composer's text as it is typed: renders once per keystroke, not per frame. */
function DraftInput({
  messages,
  placeholder,
}: {
  /** The messages typed in this composer. */
  messages: typeof demoMessages
  placeholder: string
}) {
  const messageContent = useMessageContent()
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const typingId = useTimeline(({ seconds }) => typingMessageAt(seconds))
  const message = messages.find(({ id }) => id === typingId)
  const text = message ? messageContent(message) : ''
  const typedLength = useTimeline(({ seconds }) =>
    message ? typedLengthAt(seconds, message.id, text.length) : 0,
  )
  const typed = text.slice(0, typedLength)

  useLayoutEffect(() => {
    const textarea = textareaRef.current
    if (textarea && typed) textarea.scrollTop = textarea.scrollHeight
  }, [typed])

  return (
    <div inert>
      <CommentComposerField
        ref={textareaRef}
        readOnly
        value={typed}
        mentionNames={mentionNames}
        placeholder={placeholder}
        actions={<CommentComposerActions canSend={Boolean(typed)} />}
      />
    </div>
  )
}

/** A collaborator's cursor, moved by writing `translate` each frame instead of rendering. */
function DemoCursor({
  user,
  reducedMotion,
  raised,
  toScreen,
}: {
  user: DemoUserId
  reducedMotion: boolean
  raised: boolean
  toScreen: (anchor: CursorAnchor) => Point
}) {
  const ref = useRef<HTMLDivElement>(null)

  useTimelineWrite(({ seconds }) => {
    const element = ref.current
    if (!element) return
    const { from, to, progress } = cursorAt(user, seconds, reducedMotion)
    const start = toScreen(from)
    const end = toScreen(to)
    element.style.translate = `${start.x + (end.x - start.x) * progress}px ${start.y + (end.y - start.y) * progress}px`
  })

  return (
    <div ref={ref} className={raised ? 'absolute z-40' : 'absolute'} style={{ left: 0, top: 0 }}>
      <CollaboratorCursor name={demoUsers[user].name} color={demoUsers[user].color} />
    </div>
  )
}

type DemoCanvasLayerProps = {
  reducedMotion: boolean
  threadOpen: boolean
  /** `fromMarker`: opened by pressing the marker, so the thread takes focus. */
  onThreadOpenChange: (open: boolean, fromMarker: boolean) => void
  focusThread: boolean
}

export function DemoCanvasLayer({
  reducedMotion,
  threadOpen,
  onThreadOpenChange,
  focusThread,
}: DemoCanvasLayerProps) {
  const { t } = useTranslation(['collaborationDemo', 'workflowComments'])
  const messageContent = useMessageContent()
  const markerInteractive = !useTimeline(isPlaying)
  const finished = useTimeline(isFinished)
  const marker = useTimeline(({ seconds }) => markerAt(seconds))
  const visibleMessages = useTimeline(({ seconds }) => visibleMessagesAt(seconds))
  const samViewing = useTimeline(({ seconds }) => samViewingAt(seconds))
  const replyAuthor = useTimeline(({ seconds }) => replyAuthorAt(seconds))
  const { x: vx, y: vy, zoom } = useViewport()
  const flowStore = useStoreApi()
  const canvas = useStore((state) => state.domNode)
  const direction = useDirection()
  const canvasBounds = getCommentPopupBounds({ canvas: canvas ?? null, direction })
  // The preview's minimap stands 128px tall at the canvas's bottom end.
  const popupBounds = {
    ...canvasBounds,
    collisionPadding: { ...canvasBounds.collisionPadding, bottom: 136 },
  }
  const [layer, setLayer] = useState<HTMLDivElement | null>(null)
  const [markerElement, setMarkerElement] = useState<HTMLDivElement | null>(null)
  const [popup, setPopup] = useState<HTMLDivElement | null>(null)
  const [threadBox, setThreadBox] = useState<{
    box: Box
    layer: HTMLDivElement
    popup: HTMLDivElement
  }>()
  const activeThreadBox =
    popup && layer && threadBox?.popup === popup && threadBox.layer === layer
      ? threadBox.box
      : undefined
  const listRef = useRef<HTMLDivElement>(null)
  const markerTriggerRef = useRef<HTMLButtonElement>(null)
  const returnFocusRef = useRef(false)
  const [threadHandle] = useState(createPopoverHandle)
  const threadShown = marker === 'thread' && threadOpen

  useEffect(() => {
    const list = listRef.current
    if (list && visibleMessages > 0)
      list.scrollTo({ top: list.scrollHeight, behavior: reducedMotion ? 'instant' : 'smooth' })
  }, [reducedMotion, visibleMessages])

  // Measure the thread popup whenever its size, position, or the canvas viewport changes so cursors track the reply box.
  useEffect(() => {
    if (!popup || !layer) return
    const measureThread = () => {
      const origin = layer.getBoundingClientRect()
      const rect = popup.getBoundingClientRect()
      const box = { left: rect.left - origin.left, top: rect.top - origin.top, height: rect.height }
      setThreadBox((current) =>
        current?.popup === popup &&
        current.layer === layer &&
        current.box.left === box.left &&
        current.box.top === box.top &&
        current.box.height === box.height
          ? current
          : { box, layer, popup },
      )
    }
    let frameId = requestAnimationFrame(measureThread)
    const unsubscribeViewport = flowStore.subscribe((state, previousState) => {
      if (state.transform === previousState.transform) return
      cancelAnimationFrame(frameId)
      frameId = requestAnimationFrame(measureThread)
    })
    const resizeObserver = new ResizeObserver(measureThread)
    resizeObserver.observe(popup)
    resizeObserver.observe(layer)
    const positionObserver = new MutationObserver(measureThread)
    const positionTarget = popup.parentElement ?? popup
    positionObserver.observe(positionTarget, {
      attributes: true,
      attributeFilter: ['style', 'data-side', 'data-align'],
    })
    return () => {
      cancelAnimationFrame(frameId)
      unsubscribeViewport()
      resizeObserver.disconnect()
      positionObserver.disconnect()
    }
  }, [flowStore, layer, popup])

  const toScreen = ({ x, y }: Point) => ({ x: x * zoom + vx, y: y * zoom + vy })
  const pin = toScreen(demoCommentPosition)
  const anchorToScreen = (anchor: CursorAnchor) =>
    anchor === 'reply'
      ? activeThreadBox
        ? {
            x: activeThreadBox.left + 72,
            y: activeThreadBox.top + activeThreadBox.height - 32,
          }
        : pin
      : toScreen(anchor)
  const viewing = samViewing && toScreen(demoNodePositions[samViewing])
  const participants = visibleMessages > 1 ? [demoUsers.alex, demoUsers.sam] : [demoUsers.alex]

  return (
    <div ref={setLayer} className="pointer-events-none absolute inset-0 z-5 overflow-clip">
      {viewing && (
        <div
          inert
          aria-hidden
          className="absolute flex origin-top-left"
          style={{ left: viewing.x + 206 * zoom, top: viewing.y + 17 * zoom, scale: zoom }}
        >
          <NodeEditorAvatars editors={[demoUsers.sam]} />
        </div>
      )}

      {marker && (
        <div
          ref={setMarkerElement}
          className="absolute -translate-y-full"
          style={{ left: pin.x, top: pin.y }}
        >
          {marker === 'composing' ? (
            <CommentMarker aria-hidden selected participants={participants} />
          ) : (
            <PopoverTrigger
              ref={markerTriggerRef}
              handle={threadHandle}
              disabled={!markerInteractive}
              aria-label={t(($) => $['thread.open'], {
                name: demoUsers.alex.name,
                count: visibleMessages - 1,
              })}
              className="pointer-events-auto flex rounded-[13.5px] rounded-es-[3px] disabled:cursor-default"
            >
              <CommentMarker participants={participants} selected={threadShown} />
            </PopoverTrigger>
          )}
        </div>
      )}

      <div aria-hidden>
        {(['alex', 'sam'] as const).map((user) => (
          <DemoCursor
            key={user}
            user={user}
            reducedMotion={reducedMotion}
            raised={!markerInteractive}
            toScreen={anchorToScreen}
          />
        ))}
      </div>

      <Popover open={marker === 'composing' && Boolean(markerElement)}>
        <PopoverPortal container={layer}>
          <PopoverPositioner
            anchor={markerElement}
            {...commentDraftPlacement}
            {...popupBounds}
            dir={direction}
          >
            <PopoverPopup
              inert
              aria-hidden
              initialFocus={false}
              finalFocus={false}
              className="w-80 transition-none"
            >
              <CommentComposerFrame className="shadow-lg">
                <DraftInput
                  messages={demoMessages.slice(0, 1)}
                  placeholder={t(($) => $['comments.placeholder.add'], { ns: 'workflowComments' })}
                />
              </CommentComposerFrame>
            </PopoverPopup>
          </PopoverPositioner>
        </PopoverPortal>
      </Popover>

      <Popover
        handle={threadHandle}
        open={threadShown && Boolean(markerElement)}
        onOpenChange={(open, details) => {
          const fromMarker = details.reason === 'trigger-press'
          const target = details.event.target
          const onControls =
            details.reason === 'outside-press' &&
            target instanceof Element &&
            target.closest('[data-role="demo-controls"]')
          const escapeInThread =
            details.reason === 'escape-key' && target instanceof Node && popup?.contains(target)
          const closes =
            details.reason === 'close-press' ||
            (markerInteractive && (fromMarker || escapeInThread)) ||
            (finished && details.reason !== 'escape-key' && !onControls)
          if (open ? fromMarker : closes) {
            returnFocusRef.current =
              details.reason === 'close-press' || details.reason === 'escape-key'
            onThreadOpenChange(open, fromMarker)
          } else details.cancel()
        }}
        onOpenChangeComplete={(open) => {
          if (open || !returnFocusRef.current) return
          returnFocusRef.current = false
          markerTriggerRef.current?.focus()
        }}
      >
        <PopoverPortal container={layer}>
          <PopoverPositioner
            anchor={markerElement}
            {...commentThreadPlacement}
            {...popupBounds}
            dir={direction}
          >
            <CommentThreadPopup
              ref={setPopup}
              title={t(($) => $['comments.panelTitle'], { ns: 'workflowComments' })}
              closeLabel={t(($) => $['thread.close'])}
              initialFocus={focusThread}
              finalFocus={false}
              className="nowheel nopan pointer-events-auto"
            >
              <CommentThreadList ref={listRef}>
                {demoMessages.slice(0, visibleMessages).map((message) => (
                  <CommentThreadItem
                    key={message.id}
                    className="motion-safe:transition-opacity motion-safe:duration-300 motion-safe:starting:opacity-0"
                  >
                    <CommentMessage
                      author={demoUsers[message.author]}
                      timeLabel={t(($) => $['thread.justNow'])}
                      content={messageContent(message)}
                      mentionNames={mentionNames}
                    />
                  </CommentThreadItem>
                ))}
              </CommentThreadList>
              <div aria-hidden>
                <CommentReplyBar author={demoUsers[replyAuthor]}>
                  <DraftInput
                    messages={demoMessages.slice(1)}
                    placeholder={t(($) => $['comments.placeholder.reply'], {
                      ns: 'workflowComments',
                    })}
                  />
                </CommentReplyBar>
              </div>
            </CommentThreadPopup>
          </PopoverPositioner>
        </PopoverPortal>
      </Popover>
    </div>
  )
}
