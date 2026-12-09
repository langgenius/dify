import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { RefObject } from 'react'
import type { AgentCardRefreshAttempt } from './use-agent-card-refresh'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { EditConnectionReview } from './edit-connection-review'

export function AgentCardRefreshDialog({
  agentId,
  handle,
  pending,
  finalFocus,
  onSave,
}: {
  agentId: string
  handle: DialogHandle<AgentCardRefreshAttempt>
  pending: boolean
  finalFocus: RefObject<HTMLButtonElement | null>
  onSave: (attempt: AgentCardRefreshAttempt) => void
}) {
  const { t } = useTranslation(['agentRoster', 'common'])
  const cancelRef = useRef<HTMLButtonElement>(null)

  return (
    <Dialog
      handle={handle}
      onOpenChange={(open, details) => {
        if (!open && pending && details.reason !== 'imperative-action') details.cancel()
      }}
    >
      {({ payload }) =>
        payload && (
          <DialogContent className="w-150" initialFocus={cancelRef} finalFocus={finalFocus}>
            <DialogHeader>
              <DialogTitle>{t(($) => $['external.cardRefresh.title'])}</DialogTitle>
              <DialogHeaderCloseButton
                disabled={pending}
                aria-label={t(($) => $['operation.close'], { ns: 'common' })}
              />
            </DialogHeader>
            <form
              className="contents"
              onSubmit={(event) => {
                event.preventDefault()
                onSave(payload)
              }}
            >
              <DialogBody>
                <EditConnectionReview agentId={agentId} className="pb-2" review={payload.review} />
              </DialogBody>
              <DialogFooter>
                <DialogClose
                  render={<Button ref={cancelRef} className="min-w-18" />}
                  disabled={pending}
                >
                  {t(($) => $['operation.cancel'], { ns: 'common' })}
                </DialogClose>
                <Button type="submit" variant="primary" loading={pending}>
                  {t(($) => $['external.connection.saveChanges'])}
                </Button>
              </DialogFooter>
            </form>
            <div className="shrink-0 border-t-[0.5px] border-divider-subtle bg-background-soft px-2 py-3 text-center">
              <DialogDescription>{t(($) => $['external.connection.callsHint'])}</DialogDescription>
            </div>
          </DialogContent>
        )
      }
    </Dialog>
  )
}
