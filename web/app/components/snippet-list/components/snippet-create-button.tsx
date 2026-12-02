'use client'

import { Button } from '@langgenius/dify-ui/button'
import {
  Menu,
  MenuContent,
  MenuGroup,
  MenuGroupLabel,
  MenuItem,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CreateSnippetDialog } from '@/app/components/snippets/create-snippet-dialog'
import { useCreateSnippet } from '@/app/components/snippets/hooks/use-create-snippet'
import ImportSnippetDSLDialog from '@/app/components/snippets/import-snippet-dsl-dialog'

const SnippetCreateButton = () => {
  const { t } = useTranslation(['snippet'])
  const {
    canCreateAndModifySnippet,
    createSnippetMutation,
    handleCreateSnippet,
    isCreatingSnippet,
  } = useCreateSnippet()
  const [isCreateDialogOpen, setIsCreateDialogOpen] = useState(false)
  const [isImportDialogOpen, setIsImportDialogOpen] = useState(false)
  const isSubmitting = isCreatingSnippet || createSnippetMutation.isPending

  if (!canCreateAndModifySnippet) return null

  return (
    <>
      <Menu disabled={isSubmitting}>
        <MenuTrigger
          render={
            <Button disabled={isSubmitting}>
              <span aria-hidden className="i-ri-add-line size-4" />
              <span>{t(($) => $.create)}</span>
              <span aria-hidden className="i-ri-arrow-down-s-line size-4" />
            </Button>
          }
        />
        <MenuContent align="end" sideOffset={6} className="w-57">
          <MenuGroup>
            <MenuGroupLabel>{t(($) => $.createFrom)}</MenuGroupLabel>
            <MenuItem className="gap-2" onClick={() => setIsCreateDialogOpen(true)}>
              <span
                aria-hidden
                className="i-custom-vender-line-files-file-plus-01 size-4 shrink-0"
              />
              <span>{t(($) => $.createFromBlank)}</span>
            </MenuItem>
            <MenuItem className="gap-2" onClick={() => setIsImportDialogOpen(true)}>
              <span
                aria-hidden
                className="i-custom-vender-line-files-file-arrow-01 size-4 shrink-0"
              />
              <span>{t(($) => $.importDSLFile)}</span>
            </MenuItem>
          </MenuGroup>
        </MenuContent>
      </Menu>

      {isCreateDialogOpen && (
        <CreateSnippetDialog
          isOpen={isCreateDialogOpen}
          isSubmitting={isSubmitting}
          onClose={() => setIsCreateDialogOpen(false)}
          onConfirm={async (payload) => {
            await handleCreateSnippet(payload)
            setIsCreateDialogOpen(false)
          }}
        />
      )}
      {isImportDialogOpen && (
        <ImportSnippetDSLDialog
          isOpen={isImportDialogOpen}
          onClose={() => setIsImportDialogOpen(false)}
        />
      )}
    </>
  )
}

export default SnippetCreateButton
