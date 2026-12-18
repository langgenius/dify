'use client'
import type { DialogProps } from '@langgenius/dify-ui/dialog'
import { CreateAppDialogShell } from '../dialog-shell'
import AppList from './template-list'

type CreateAppDialogProps = Pick<DialogProps, 'handle' | 'open' | 'onOpenChange' | 'actionsRef'> & {
  onCreateFromBlank?: () => void
  onCreated?: () => void
  templateMode?: 'agent'
}

const CreateAppTemplateDialog = ({
  onCreateFromBlank,
  onCreated,
  templateMode,
  ...rootProps
}: CreateAppDialogProps) => {
  return (
    <CreateAppDialogShell {...rootProps}>
      <AppList
        onCreateFromBlank={onCreateFromBlank}
        onCreated={onCreated}
        templateMode={templateMode}
      />
    </CreateAppDialogShell>
  )
}

export default CreateAppTemplateDialog
