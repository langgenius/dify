import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useAtomValue, useSetAtom } from 'jotai'
import { Suspense, useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import ErrorBoundary from '@/app/components/base/error-boundary'
import { useWorkflowAppSelector as useStore } from '@/app/components/workflow-app/store/workflow'
import { DifyBuilderAttachmentScope } from '../composer/attachment-scope'
import { DifyBuilderConversation } from '../conversation'
import { DifyBuilderLocaleProvider } from '../i18n/locale-provider'
import { useDifyBuilderLocale } from '../i18n/use-builder-locale'
import {
  difyBuilderConversationAtom,
  difyBuilderConversationHasMoreAtom,
  difyBuilderConversationLoadingAtom,
  difyBuilderLocalUserMessageAtom,
  difyBuilderSessionViewAtom,
} from '../session/state'
import {
  difyBuilderAbandonTaskAtom,
  difyBuilderCanAbandonTaskAtom,
  difyBuilderCanClearConversationAtom,
  difyBuilderCanvasReadyAtom,
  difyBuilderClearConversationAtom,
  difyBuilderHasSessionAtom,
  difyBuilderInteractionBusyAtom,
  difyBuilderInterruptedAtom,
  difyBuilderLoadOlderConversationAtom,
  difyBuilderLocalInteractionResponseAtom,
  difyBuilderSessionIdAtom,
  difyBuilderViewVersionAtom,
} from '../state'
import { DifyBuilderPanelBackground } from './background'
import { DifyBuilderPanelEmptyState } from './empty-state'
import { DifyBuilderPanelFooter } from './footer'
import { DifyBuilderPanelHeader } from './header'
import { ResizableBuilderPanel } from './resizable-panel'

const AUTO_SCROLL_BOTTOM_THRESHOLD = 24
type DifyBuilderPanelProps = { minimumEditorWidth?: number }

const DifyBuilderPanelContent = ({ minimumEditorWidth }: DifyBuilderPanelProps) => {
  const locale = useDifyBuilderLocale()
  const { t } = useTranslation(['common', 'difyBuilder'], { lng: locale })
  const setShowDifyBuilderPanel = useStore((state) => state.setShowDifyBuilderPanel)
  const view = useAtomValue(difyBuilderSessionViewAtom)
  const conversation = useAtomValue(difyBuilderConversationAtom)
  const conversationHasMore = useAtomValue(difyBuilderConversationHasMoreAtom)
  const conversationLoading = useAtomValue(difyBuilderConversationLoadingAtom)
  const localUserMessage = useAtomValue(difyBuilderLocalUserMessageAtom)
  const localInteractionResponse = useAtomValue(difyBuilderLocalInteractionResponseAtom)
  const hasSession = useAtomValue(difyBuilderHasSessionAtom)
  const interactionBusy = useAtomValue(difyBuilderInteractionBusyAtom)
  const canClearConversation = useAtomValue(difyBuilderCanClearConversationAtom)
  const canvasReady = useAtomValue(difyBuilderCanvasReadyAtom)
  const interrupted = useAtomValue(difyBuilderInterruptedAtom)
  const sessionId = useAtomValue(difyBuilderSessionIdAtom)
  const viewVersion = useAtomValue(difyBuilderViewVersionAtom)
  const clearConversation = useSetAtom(difyBuilderClearConversationAtom)
  const abandonTask = useSetAtom(difyBuilderAbandonTaskAtom)
  const canAbandonTask = useAtomValue(difyBuilderCanAbandonTaskAtom)
  const [confirmation, setConfirmation] = useState<'clear' | 'abandon' | null>(null)
  const loadOlderConversation = useSetAtom(difyBuilderLoadOlderConversationAtom)
  const panelTitleRef = useRef<HTMLHeadingElement>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const pinnedToBottomRef = useRef(true)

  const scrollToBottomIfPinned = useCallback(() => {
    const scrollContainer = scrollRef.current
    if (!scrollContainer || !pinnedToBottomRef.current) return
    scrollContainer.scrollTo({ top: scrollContainer.scrollHeight })
  }, [])

  useEffect(() => {
    scrollToBottomIfPinned()
  }, [
    conversation.length,
    interactionBusy,
    localInteractionResponse?.localId,
    localUserMessage?.localId,
    scrollToBottomIfPinned,
    viewVersion,
  ])

  const handleScroll = useCallback(() => {
    const scrollContainer = scrollRef.current
    if (!scrollContainer) return
    const distanceFromBottom =
      scrollContainer.scrollHeight - scrollContainer.scrollTop - scrollContainer.clientHeight
    pinnedToBottomRef.current = distanceFromBottom <= AUTO_SCROLL_BOTTOM_THRESHOLD
  }, [])

  const handleLoadOlderConversation = useCallback(async () => {
    const scrollContainer = scrollRef.current
    const previousScrollHeight = scrollContainer?.scrollHeight ?? 0
    const loaded = await loadOlderConversation()
    if (!loaded || !scrollContainer) return
    requestAnimationFrame(() => {
      scrollContainer.scrollTop += scrollContainer.scrollHeight - previousScrollHeight
    })
  }, [loadOlderConversation])

  const handleReset = async () => {
    const operation = confirmation
    setConfirmation(null)
    if (operation === 'abandon') await abandonTask()
    else if (operation === 'clear' && (await clearConversation())) pinnedToBottomRef.current = true
  }

  return (
    <ResizableBuilderPanel
      label={t(($) => $.panelTitle, { ns: 'difyBuilder' })}
      minimumEditorWidth={minimumEditorWidth}
    >
      <div className="relative flex min-w-0 grow flex-col overflow-hidden rounded-xl shadow-xl inset-ring-[0.5px] inset-ring-components-panel-border">
        <DifyBuilderPanelBackground />

        <DifyBuilderPanelHeader
          resetDisabled={!canClearConversation}
          abandonDisabled={!canAbandonTask}
          titleRef={panelTitleRef}
          onReset={() => setConfirmation('clear')}
          onAbandon={() => setConfirmation('abandon')}
          onClose={() => setShowDifyBuilderPanel(false)}
        />

        <div
          ref={scrollRef}
          className="relative isolate min-h-0 grow overflow-y-auto"
          onScroll={handleScroll}
        >
          {hasSession ? (
            <>
              {conversationHasMore && (
                <div className="flex justify-center px-4 pt-3">
                  <Button
                    size="sm"
                    variant="secondary"
                    loading={conversationLoading}
                    onClick={() => void handleLoadOlderConversation()}
                  >
                    {t(($) => $['operation.more'], { ns: 'common' })}
                  </Button>
                </div>
              )}
              <ErrorBoundary key={sessionId}>
                <Suspense
                  fallback={
                    <div
                      role="status"
                      aria-label={t(($) => $.loading, { ns: 'common' })}
                      className="flex flex-col gap-3 px-4 py-4"
                    >
                      <SkeletonText className="w-1/2 text-sm leading-5" />
                      <div>
                        <SkeletonText className="w-full text-sm leading-5" />
                        <SkeletonText className="w-3/4 text-sm leading-5" />
                      </div>
                    </div>
                  }
                >
                  <DifyBuilderConversation
                    items={conversation}
                    attachments={view?.conversation_cleared ? [] : view?.attachments}
                    localInteractionResponse={
                      localInteractionResponse?.sessionId === sessionId
                        ? localInteractionResponse
                        : null
                    }
                    localUserMessage={
                      localUserMessage?.sessionId === null ||
                      localUserMessage?.sessionId === sessionId
                        ? localUserMessage
                        : null
                    }
                    busy={!view?.conversation_cleared && (interactionBusy || !canvasReady)}
                    interrupted={interrupted}
                    onStreamingContentChange={scrollToBottomIfPinned}
                  />
                </Suspense>
              </ErrorBoundary>
            </>
          ) : (
            <DifyBuilderPanelEmptyState />
          )}
        </div>

        <DifyBuilderPanelFooter focusTargetRef={panelTitleRef} />
        <AlertDialog
          open={confirmation !== null}
          onOpenChange={(open) => !open && setConfirmation(null)}
        >
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>
                {confirmation === 'abandon'
                  ? t(($) => $['taskControl.abandon'], { ns: 'difyBuilder' })
                  : t(($) => $.reset, { ns: 'difyBuilder' })}
              </AlertDialogTitle>
              {confirmation === 'clear' && (
                <AlertDialogDescription>
                  {t(($) => $['clearConversation.description'], { ns: 'difyBuilder' })}
                </AlertDialogDescription>
              )}
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancelButton>
                {t(($) => $['operation.cancel'], { ns: 'common' })}
              </AlertDialogCancelButton>
              <AlertDialogConfirmButton onClick={() => void handleReset()}>
                {confirmation === 'clear'
                  ? t(($) => $.reset, { ns: 'difyBuilder' })
                  : t(($) => $['operation.confirm'], { ns: 'common' })}
              </AlertDialogConfirmButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </div>
    </ResizableBuilderPanel>
  )
}

const DifyBuilderPanel = (props: DifyBuilderPanelProps) => (
  <DifyBuilderAttachmentScope>
    <DifyBuilderLocaleProvider>
      <DifyBuilderPanelContent {...props} />
    </DifyBuilderLocaleProvider>
  </DifyBuilderAttachmentScope>
)

export default DifyBuilderPanel
