'use client'
import { CreateAppDialogShell } from '../dialog-shell'
import AppList from './template-list'

type CreateAppDialogProps = {
  open: boolean
  onClose: () => void
  onCreateFromBlank?: () => void
  onCreated?: () => void
  templateMode?: 'agent'
}

const CreateAppTemplateDialog = ({
  open,
  onClose,
  onCreateFromBlank,
  onCreated,
  templateMode,
}: CreateAppDialogProps) => {
  return (
    <CreateAppDialogShell open={open} onClose={onClose}>
      <AppList
        onCreateFromBlank={onCreateFromBlank}
        onCreated={onCreated}
        templateMode={templateMode}
      />
    </CreateAppDialogShell>
  )
}

export default CreateAppTemplateDialog
