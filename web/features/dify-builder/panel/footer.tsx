import type { ReactNode, RefObject } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useAtomValue, useSetAtom } from 'jotai'
import { Suspense, useLayoutEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { SkeletonContainer, SkeletonRectangle } from '@/app/components/base/skeleton'
import DifyBuilderComposer from '../composer'
import { useDifyBuilderLocale } from '../i18n/use-builder-locale'
import { useBuilderText } from '../i18n/use-builder-text'
import { DifyBuilderInteractionDock } from '../interactions/interaction-dock'
import { isModelStatusErrorCode } from '../session/errors'
import {
  difyBuilderLifecycleControlAtom,
  difyBuilderMaterialControlAtom,
  difyBuilderRetryableMessageAtom,
  difyBuilderSessionBusyAtom,
  difyBuilderSessionErrorCodeAtom,
  difyBuilderTaskControlAtom,
  isUnknownFixControl,
} from '../session/state'
import {
  difyBuilderActiveInteractionAtom,
  difyBuilderCanRetryFailedMessageAtom,
  difyBuilderCanvasReadyAtom,
  difyBuilderCanvasRefreshFailedAtom,
  difyBuilderCanvasRefreshingAtom,
  difyBuilderCheckLifecycleControlAtom,
  difyBuilderCheckMaterialAtom,
  difyBuilderDecisionAtom,
  difyBuilderErrorAtom,
  difyBuilderInteractionBusyAtom,
  difyBuilderInteractionRefAtom,
  difyBuilderInterruptedAtom,
  difyBuilderLocalInteractionResponseAtom,
  difyBuilderPendingFixAtom,
  difyBuilderRecheckReadyAtom,
  difyBuilderRetryCanvasRefreshAtom,
  difyBuilderRetryFailedMessageAtom,
  difyBuilderRunActiveAtom,
  difyBuilderSessionIdAtom,
  difyBuilderSubmitActionAtom,
  difyBuilderTaskControlOperationAtom,
  difyBuilderViewVersionAtom,
} from '../state'

const CanvasSyncRetryButton = () => {
  const locale = useDifyBuilderLocale()
  const { t } = useTranslation(['workflow'], { lng: locale })
  const canvasRefreshing = useAtomValue(difyBuilderCanvasRefreshingAtom)
  const interactionBusy = useAtomValue(difyBuilderInteractionBusyAtom)
  const retryCanvasRefresh = useSetAtom(difyBuilderRetryCanvasRefreshAtom)

  return (
    <Button
      size="sm"
      variant="secondary"
      loading={canvasRefreshing}
      disabled={interactionBusy && !canvasRefreshing}
      onClick={() => retryCanvasRefresh()}
    >
      {t(($) => $['common.retryCanvasSync'])}
    </Button>
  )
}

const AnimatedInteractionDock = ({
  children,
  focusTargetRef,
  visible,
}: {
  children: ReactNode
  focusTargetRef: RefObject<HTMLElement | null>
  visible: boolean
}) => {
  const dockRef = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    const dock = dockRef.current
    if (!dock) return

    // Move focus before either attribute hides the focused control from accessibility APIs.
    if (!visible && dock.contains(dock.ownerDocument.activeElement)) {
      focusTargetRef.current?.focus({ preventScroll: true })
    }
    dock.inert = !visible
    if (visible) dock.removeAttribute('aria-hidden')
    else dock.setAttribute('aria-hidden', 'true')
  }, [focusTargetRef, visible])

  return (
    <div
      ref={dockRef}
      className={cn(
        'transition-[opacity,transform] ease-out motion-reduce:translate-y-0 motion-reduce:duration-0',
        visible
          ? 'translate-y-0 opacity-100 duration-160 starting:translate-y-3 starting:opacity-0'
          : 'translate-y-3 opacity-0 duration-120',
        !visible && 'pointer-events-none absolute inset-x-0 bottom-0',
      )}
    >
      {children}
    </div>
  )
}

export const DifyBuilderPanelFooter = ({
  focusTargetRef,
}: {
  focusTargetRef: RefObject<HTMLElement | null>
}) => {
  const { locale } = useBuilderText()
  const { t } = useTranslation(['common', 'difyBuilder'], { lng: locale })
  const taskControlOperation = useAtomValue(difyBuilderTaskControlOperationAtom)
  const commandBusy = useAtomValue(difyBuilderSessionBusyAtom)
  const taskControl = useAtomValue(difyBuilderTaskControlAtom)
  const canvasRefreshFailed = useAtomValue(difyBuilderCanvasRefreshFailedAtom)
  const canvasReady = useAtomValue(difyBuilderCanvasReadyAtom)
  const activeInteraction = useAtomValue(difyBuilderActiveInteractionAtom)
  const interactionRef = useAtomValue(difyBuilderInteractionRefAtom)
  const decision = useAtomValue(difyBuilderDecisionAtom)
  const error = useAtomValue(difyBuilderErrorAtom)
  const interactionBusy = useAtomValue(difyBuilderInteractionBusyAtom)
  const interrupted = useAtomValue(difyBuilderInterruptedAtom)
  const localInteractionResponse = useAtomValue(difyBuilderLocalInteractionResponseAtom)
  const recheckReady = useAtomValue(difyBuilderRecheckReadyAtom)
  const runActive = useAtomValue(difyBuilderRunActiveAtom)
  const pendingFix = useAtomValue(difyBuilderPendingFixAtom)
  const lifecycleControl = useAtomValue(difyBuilderLifecycleControlAtom)
  const materialControl = useAtomValue(difyBuilderMaterialControlAtom)
  const errorCode = useAtomValue(difyBuilderSessionErrorCodeAtom)
  const retryableMessage = useAtomValue(difyBuilderRetryableMessageAtom)
  const canRetryFailedMessage = useAtomValue(difyBuilderCanRetryFailedMessageAtom)
  const sessionId = useAtomValue(difyBuilderSessionIdAtom)
  const viewVersion = useAtomValue(difyBuilderViewVersionAtom)
  const submitInteraction = useSetAtom(difyBuilderSubmitActionAtom)
  const checkLifecycleControl = useSetAtom(difyBuilderCheckLifecycleControlAtom)
  const checkMaterial = useSetAtom(difyBuilderCheckMaterialAtom)
  const retryFailedMessage = useSetAtom(difyBuilderRetryFailedMessageAtom)
  const interactionPending = Boolean(interactionRef || decision)
  const interactionSubmitted = Boolean(
    localInteractionResponse?.sessionId === sessionId &&
    localInteractionResponse.baseVersion === viewVersion,
  )
  const interactionVisible =
    interactionPending &&
    !interactionSubmitted &&
    (pendingFix ||
      ((!runActive || interrupted) && taskControl === null && taskControlOperation !== 'resume'))
  const formVisible =
    interactionVisible &&
    (activeInteraction?.card.kind === 'form' ||
      activeInteraction?.card.kind === 'resource_select' ||
      Boolean(decision?.options?.length))
  const dockBusy = pendingFix
    ? lifecycleControl !== null || taskControl !== null
    : interactionBusy || !canvasReady
  const interactionKey = interactionRef
    ? `${sessionId}:${interactionRef.action_id}:${interactionRef.card_seq}`
    : decision
      ? `${sessionId}:choice:${viewVersion}`
      : 'composer'

  const hasSavedMessageRetry =
    Boolean(sessionId && retryableMessage?.sessionId === sessionId) &&
    !isModelStatusErrorCode(errorCode)

  return (
    <footer className="relative z-10 shrink-0 pb-2">
      <div
        aria-hidden
        className="pointer-events-none absolute inset-x-0 bottom-full h-6 bg-linear-to-t from-background-gradient-bg-fill-chat-bg-2 to-transparent"
      />
      {error && (
        <div
          role="alert"
          className="mx-4 mb-2 rounded-lg bg-state-destructive-hover px-2 py-1.5 system-xs-regular wrap-anywhere text-text-destructive"
        >
          {error}
        </div>
      )}
      {hasSavedMessageRetry && (
        <div
          role="status"
          className="mx-4 mb-2 flex items-center justify-between gap-2 rounded-lg bg-state-warning-hover px-2 py-1.5 text-text-secondary"
        >
          <span className="system-xs-regular">
            {t(($) => $.retryFailedMessage, { ns: 'difyBuilder' })}
          </span>
          <Button
            size="sm"
            variant="secondary"
            loading={commandBusy}
            disabled={!canRetryFailedMessage}
            onClick={() => void retryFailedMessage()}
          >
            {t(($) => $['operation.retry'], { ns: 'common' })}
          </Button>
        </div>
      )}
      {isUnknownFixControl(lifecycleControl) && (
        <p className="mx-4 mb-2 system-xs-regular text-text-warning">
          {t(($) => $['fixControl.unknown'], { ns: 'difyBuilder' })}
        </p>
      )}
      {lifecycleControl?.phase === 'unknown' && (
        <div className="mx-4 mb-2 flex justify-end">
          <Button
            size="sm"
            variant="secondary"
            loading={commandBusy}
            onClick={() => void checkLifecycleControl()}
          >
            {t(($) => $['operation.retry'], { ns: 'common' })}
          </Button>
        </div>
      )}
      {materialControl?.phase === 'unknown' && (
        <div className="mx-4 mb-2 flex justify-end">
          <Button
            size="sm"
            variant="secondary"
            loading={commandBusy}
            onClick={() => void checkMaterial()}
          >
            {t(($) => $['operation.retry'], { ns: 'common' })}
          </Button>
        </div>
      )}
      {canvasRefreshFailed && (
        <div className="mx-4 mb-2 flex justify-end">
          <Suspense
            fallback={
              <SkeletonRectangle
                role="status"
                aria-label={t(($) => $.loading, { ns: 'common' })}
                className="my-0 h-7 w-28 rounded-md"
              />
            }
          >
            <CanvasSyncRetryButton />
          </Suspense>
        </div>
      )}
      <div className="relative">
        <Suspense
          fallback={
            <SkeletonContainer
              role="status"
              aria-label={t(($) => $.loading, { ns: 'common' })}
              className="mx-4 gap-3 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-4"
            >
              <SkeletonRectangle aria-hidden className="h-4 w-1/2" />
              <SkeletonRectangle aria-hidden className="h-18 w-full rounded-lg" />
            </SkeletonContainer>
          }
        >
          {interactionPending && (
            <AnimatedInteractionDock
              key={interactionKey}
              focusTargetRef={focusTargetRef}
              visible={interactionVisible}
            >
              <DifyBuilderInteractionDock
                activeInteraction={activeInteraction}
                busy={dockBusy}
                decision={decision}
                interactionPending={Boolean(interactionRef)}
                recheckReady={recheckReady}
                submitInteraction={submitInteraction}
              />
            </AnimatedInteractionDock>
          )}
          <DifyBuilderComposer attachmentsOnly={interactionVisible} hideStop={formVisible} />
        </Suspense>
      </div>
    </footer>
  )
}
