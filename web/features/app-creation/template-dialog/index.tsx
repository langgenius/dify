'use client'
import { useTranslation } from 'react-i18next'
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
  const { t } = useTranslation(['app'])

  return (
    <CreateAppDialogShell
      open={open}
      title={t(($) => $['newApp.startFromTemplate'], { ns: 'app' })}
      onClose={onClose}
    >
      <AppList
        onCreateFromBlank={onCreateFromBlank}
        onCreated={onCreated}
        templateMode={templateMode}
      />
    </CreateAppDialogShell>
  )
}

export default CreateAppTemplateDialog
