import type { ButtonProps } from '@langgenius/dify-ui/button'
import type { DialogActions } from '@langgenius/dify-ui/dialog'
import type { PluginPayload } from '../types'
import type { FormSchema } from '@/app/components/base/form/types'
import { Button } from '@langgenius/dify-ui/button'
import { Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { memo, useRef } from 'react'
import { useIsSavingApiKey } from '../hooks/use-credential-saving'
import { ApiKeyDialogContent } from './api-key-dialog'

export type AddApiKeyButtonProps = {
  pluginPayload: PluginPayload
  buttonVariant?: ButtonProps['variant']
  buttonText?: string
  disabled?: boolean
  onUpdate?: () => void
  formSchemas?: FormSchema[]
}

const AddApiKeyButton = ({
  pluginPayload,
  buttonVariant = 'secondary-accent',
  buttonText = 'Use Api Key',
  disabled,
  onUpdate,
  formSchemas,
}: AddApiKeyButtonProps) => {
  const dialogActionsRef = useRef<DialogActions>(null)
  const isSaving = useIsSavingApiKey(pluginPayload)

  return (
    <Dialog
      actionsRef={dialogActionsRef}
      disablePointerDismissal
      onOpenChange={(open, details) => {
        if (!open && isSaving && details.reason !== 'imperative-action') details.cancel()
      }}
    >
      <DialogTrigger
        disabled={disabled}
        render={<Button className="w-full" variant={buttonVariant} />}
      >
        {buttonText}
      </DialogTrigger>
      <ApiKeyDialogContent
        pluginPayload={pluginPayload}
        formSchemas={formSchemas}
        onClose={() => dialogActionsRef.current?.close()}
        onUpdate={onUpdate}
      />
    </Dialog>
  )
}

export default memo(AddApiKeyButton)
