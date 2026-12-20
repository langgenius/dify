'use client'

import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { useAtomValue } from 'jotai'
import { useState } from 'react'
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
}

export function RosterCreateMenu({ onImportDSL }: RosterCreateMenuProps) {
  const [createDialog] = useState(() => createDialogHandle())
  const [templateDialog] = useState(() => createDialogHandle())
  const canCreate = useCanCreateAgents()
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const canCreateFromTemplate = deploymentEdition === 'CLOUD' && onImportDSL !== undefined

  if (!canCreate && !onImportDSL) return null

  return (
    <>
      <CreateAppMenu
        onCreateBlank={canCreate ? () => createDialog.open(null) : undefined}
        onImportDSL={onImportDSL}
        onCreateTemplate={canCreateFromTemplate ? () => templateDialog.open(null) : undefined}
      />
      {canCreateFromTemplate && (
        <CreateAppTemplateDialog
          handle={templateDialog}
          templateMode="agent"
          // An Agent without a bound agent redirects to this roster, which stays mounted.
          onCreated={() => templateDialog.close()}
        />
      )}
      {canCreate && <CreateAgentDialog handle={createDialog} />}
    </>
  )
}
