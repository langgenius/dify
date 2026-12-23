import type { PopoverProps } from '@langgenius/dify-ui/popover'
import type { ComponentProps } from 'react'
import type { ModelProvider } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { memo, useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import Authorized from './authorized'
import { getCustomModels } from './hooks/get-custom-models'

type ManageCustomModelCredentialsProps = Pick<PopoverProps, 'onOpenChange'> & {
  provider: ModelProvider
  isOpen?: PopoverProps['open']
}
const ManageCustomModelCredentials = ({
  provider,
  isOpen,
  onOpenChange,
}: ManageCustomModelCredentialsProps) => {
  const { t } = useTranslation(['common', 'modelProvider'])
  const customModels = getCustomModels(provider)
  const noModels = !customModels.length

  const renderTrigger = useCallback(
    (open: boolean, triggerProps: ComponentProps<'button'>) => {
      const Item = (
        <Button
          {...triggerProps}
          variant="ghost"
          size="sm"
          className={cn('me-0.5 text-text-tertiary', open && 'bg-components-button-ghost-bg-hover')}
        >
          {t(($) => $['modelProvider.auth.manageCredentials'], { ns: 'modelProvider' })}
        </Button>
      )
      return Item
    },
    [t],
  )

  if (noModels) return null

  return (
    <Authorized
      provider={provider}
      isModelCredential
      items={customModels.map((model) => ({
        model,
        credentials: model.available_model_credentials ?? [],
        selectedCredential: model.current_credential_id
          ? {
              credential_id: model.current_credential_id,
              credential_name: model.current_credential_name,
            }
          : undefined,
      }))}
      renderTrigger={renderTrigger}
      isOpen={isOpen}
      onOpenChange={onOpenChange}
      hideAddAction
      disableItemClick
      popupTitle={t(($) => $['modelProvider.auth.customModelCredentials'], { ns: 'modelProvider' })}
      showModelTitle
      disableDeleteButShowAction
      disableDeleteTip={t(($) => $['modelProvider.auth.customModelCredentialsDeleteTip'], {
        ns: 'modelProvider',
      })}
    />
  )
}

export default memo(ManageCustomModelCredentials)
