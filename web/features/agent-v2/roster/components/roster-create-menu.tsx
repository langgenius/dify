'use client'

import type { DialogActions } from '@langgenius/dify-ui/dialog'
import { Button } from '@langgenius/dify-ui/button'
import { useAtomValue } from 'jotai'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CreateAppMenu } from '@/app/components/app/create-app-menu'
import { useCanCreateAgents } from '@/features/agent-v2/permissions'
import CreateAppTemplateDialog from '@/features/app-creation/template-dialog'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { CreateAgentDialog } from './create-agent-dialog'

type RosterCreateMenuProps = {
  /**
   * Opens the DSL import dialog the roster owns; omitted when the user cannot import.
   * Creating from a template imports a DSL too, so it follows the same permission.
   */
  onImportDSL?: () => void
  onOpenCreationLimit?: () => void
}

export function RosterCreateMenu({ onImportDSL, onOpenCreationLimit }: RosterCreateMenuProps) {
  const { t } = useTranslation(['common'])
  const [createDialogOpen, setCreateDialogOpen] = useState(false)
  const [templateDialogOpen, setTemplateDialogOpen] = useState(false)
  const templateDialogActionsRef = useRef<DialogActions>(null)
  const canCreate = useCanCreateAgents()
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const canCreateFromTemplate = deploymentEdition === 'CLOUD' && onImportDSL !== undefined

  if (!canCreate && !onImportDSL) return null

  if (onOpenCreationLimit)
    return (
      <Button
        variant="primary"
        size="md"
        className="px-2 whitespace-nowrap shadow-xs shadow-shadow-shadow-3"
        aria-haspopup="dialog"
        onClick={onOpenCreationLimit}
      >
        <span aria-hidden className="i-ri-lock-line size-4 shrink-0" />
        <span>{t(($) => $['operation.create'])}</span>
        <span aria-hidden className="i-ri-arrow-down-s-line size-4 shrink-0" />
      </Button>
    )

  return (
    <>
      <CreateAppMenu
        onCreateBlank={canCreate ? () => setCreateDialogOpen(true) : undefined}
        onImportDSL={onImportDSL}
        onCreateTemplate={canCreateFromTemplate ? () => setTemplateDialogOpen(true) : undefined}
      />
      {canCreateFromTemplate && (
        <CreateAppTemplateDialog
          open={templateDialogOpen}
          templateMode="agent"
          actionsRef={templateDialogActionsRef}
          onOpenChange={setTemplateDialogOpen}
          // An Agent without a bound agent redirects to this roster, which stays mounted.
          onCreated={() => templateDialogActionsRef.current?.close()}
        />
      )}
      {canCreate && (
        <CreateAgentDialog open={createDialogOpen} onOpenChange={setCreateDialogOpen} />
      )}
    </>
  )
}
