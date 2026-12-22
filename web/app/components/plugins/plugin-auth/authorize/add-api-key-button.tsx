import type { ButtonProps } from '@langgenius/dify-ui/button'
import type { PluginPayload } from '../types'
import type { FormSchema } from '@/app/components/base/form/types'
import { Button } from '@langgenius/dify-ui/button'
import { memo, useState } from 'react'
import ApiKeyModal from './api-key-modal'

export type AddApiKeyButtonProps = {
  pluginPayload: PluginPayload
  buttonVariant?: ButtonProps['variant']
  buttonText?: string
  disabled?: boolean
  onUpdate?: () => void
  formSchemas?: FormSchema[]
  /**
   * If provided, clicking the button calls this callback instead of mounting
   * the modal inline. Use this when the button lives inside a Popover that
   * would unmount the modal on outside-click; the parent should render the
   * ApiKeyModal at a level above the Popover.
   */
  onClick?: () => void
}
const EMPTY_FORM_SCHEMAS: FormSchema[] = []

const AddApiKeyButton = ({
  pluginPayload,
  buttonVariant = 'secondary-accent',
  buttonText = 'Use Api Key',
  disabled,
  onUpdate,
  formSchemas = EMPTY_FORM_SCHEMAS,
  onClick,
}: AddApiKeyButtonProps) => {
  const [isApiKeyModalOpen, setIsApiKeyModalOpen] = useState(false)
  const [isApiKeyModalMounted, setIsApiKeyModalMounted] = useState(false)
  const handleClick =
    onClick ??
    (() => {
      setIsApiKeyModalMounted(true)
      setIsApiKeyModalOpen(true)
    })

  return (
    <>
      <Button className="w-full" variant={buttonVariant} onClick={handleClick} disabled={disabled}>
        {buttonText}
      </Button>
      {
        // Only mount the modal here when in uncontrolled mode (no onClick prop).
        !onClick && isApiKeyModalMounted && (
          <ApiKeyModal
            open={isApiKeyModalOpen}
            onOpenChange={setIsApiKeyModalOpen}
            pluginPayload={pluginPayload}
            onClose={() => setIsApiKeyModalOpen(false)}
            onUpdate={onUpdate}
            formSchemas={formSchemas}
          />
        )
      }
    </>
  )
}

export default memo(AddApiKeyButton)
