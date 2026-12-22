'use client'

import { Button } from '@langgenius/dify-ui/button'
import {
  DialogBody,
  DialogClose,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'

/**
 * Asks before reindexing: chunks are rebuilt from the source file, which overwrites any edit
 * made to a chunk inside the knowledge base (such as adopting another document's statement).
 */
export function ReindexConfirmDialogContent({
  confirmLabel,
  onConfirm,
  scope,
}: {
  /** The confirm button's wording when more than one document is reindexed. */
  confirmLabel?: string
  onConfirm: () => void
  /** What is reindexed, when the page behind the dialog does not already say (a selection). */
  scope?: string
}) {
  const { t } = useTranslation(['knowledgeDocuments'])
  const { t: tCommon } = useTranslation(['common'])
  const confirmedRef = useRef(false)

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t(($) => $.reindexConfirmTitle)}</DialogTitle>
        <DialogDescription>{t(($) => $.reindexConfirmDescription)}</DialogDescription>
      </DialogHeader>
      {scope && (
        <DialogBody>
          <p className="system-sm-medium text-text-secondary">{scope}</p>
        </DialogBody>
      )}
      <DialogFooter>
        <DialogClose render={<Button />}>{tCommon(($) => $['operation.cancel'])}</DialogClose>
        <Button
          variant="primary"
          onClick={() => {
            // The popup stays on screen while it animates out: a second click then must not
            // start a second reindex.
            if (confirmedRef.current) return
            confirmedRef.current = true
            onConfirm()
          }}
        >
          {confirmLabel ?? t(($) => $.reindexDocument)}
        </Button>
      </DialogFooter>
    </>
  )
}
