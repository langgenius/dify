'use client'

import { useAtomValue } from 'jotai'
import { useState } from 'react'
import { CreateAppMenu } from '@/app/components/app/create-app-menu'
import { useCanCreateAgents, useCanImportAgents } from '@/features/agent-v2/permissions'
import CreateFromDSLDialog from '@/features/app-creation/dsl-dialog'
import CreateAppTemplateDialog from '@/features/app-creation/template-dialog'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { CreateAgentDialog } from './create-agent-dialog'

export function RosterCreateMenu() {
  const [createDialogOpen, setCreateDialogOpen] = useState(false)
  const [importDialogOpen, setImportDialogOpen] = useState(false)
  const [templateDialogOpen, setTemplateDialogOpen] = useState(false)
  const canCreate = useCanCreateAgents()
  const canImport = useCanImportAgents()
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const canCreateFromTemplate = deploymentEdition === 'CLOUD' && canImport

  if (!canCreate && !canImport) return null

  return (
    <>
      <CreateAppMenu
        onCreateBlank={canCreate ? () => setCreateDialogOpen(true) : undefined}
        onImportDSL={canImport ? () => setImportDialogOpen(true) : undefined}
        onCreateTemplate={canCreateFromTemplate ? () => setTemplateDialogOpen(true) : undefined}
      />
      {canCreateFromTemplate && (
        <CreateAppTemplateDialog
          open={templateDialogOpen}
          templateMode="agent"
          onClose={() => setTemplateDialogOpen(false)}
          // An Agent without a bound agent redirects to this roster, which stays mounted.
          onCreated={() => setTemplateDialogOpen(false)}
        />
      )}
      {canCreate && (
        <CreateAgentDialog open={createDialogOpen} onOpenChange={setCreateDialogOpen} />
      )}
      {canImport && (
        <CreateFromDSLDialog
          open={importDialogOpen}
          destination="roster"
          onClose={() => setImportDialogOpen(false)}
        />
      )}
    </>
  )
}
