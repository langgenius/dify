import type { PopoverActions, PopoverProps } from '@langgenius/dify-ui/popover'
import type { ModelProvider } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import ModelIcon from '../model-icon'
import { modelCredentialDialog, preloadModelCredentialDialog } from '../model-modal/handle'
import { getCanAddedModels } from './hooks/get-custom-models'

type AddCustomModelProps = Pick<PopoverProps, 'open' | 'onOpenChange'> & {
  provider: ModelProvider
}

export default function AddCustomModel({ provider, open, onOpenChange }: AddCustomModelProps) {
  const { t } = useTranslation(['modelProvider', 'plugin'])
  const actionsRef = useRef<PopoverActions>(null)
  const { canUseCredential, canCreateCredential } = useCredentialPermissions()
  const models = getCanAddedModels(provider)
  const canCreate = canCreateCredential && provider.allow_custom_token !== false
  const isBlocked = models.length ? !canUseCredential && !canCreateCredential : !canCreate
  const openNewModelForm = () =>
    modelCredentialDialog.openWithPayload({ type: 'new-model', provider })

  return (
    <Popover open={open} onOpenChange={onOpenChange} actionsRef={actionsRef}>
      <Tooltip disabled={!isBlocked}>
        <TooltipTrigger
          render={
            <PopoverTrigger
              onClick={(event) => {
                if (models.length) return
                event.preventBaseUIHandler()
                if (canCreate) openNewModelForm()
              }}
              onPointerEnter={preloadModelCredentialDialog}
              onFocus={preloadModelCredentialDialog}
              render={
                <Button
                  variant="ghost"
                  size="sm"
                  className={cn(
                    'text-text-tertiary data-popup-open:bg-components-button-ghost-bg-hover',
                    isBlocked && 'cursor-not-allowed opacity-50',
                  )}
                />
              }
            />
          }
        >
          <span aria-hidden="true" className="i-ri-add-circle-fill size-3.5" />
          {t(($) => $['modelProvider.addModel'], { ns: 'modelProvider' })}
        </TooltipTrigger>
        <TooltipContent>
          {t(($) => $['auth.credentialUnavailable'], { ns: 'plugin' })}
        </TooltipContent>
      </Tooltip>
      <PopoverContent align="end" sideOffset={4} className="w-80">
        <PopoverTitle className="sr-only">
          {t(($) => $['modelProvider.addModel'], { ns: 'modelProvider' })}
        </PopoverTitle>
        <div className="max-h-76 overflow-y-auto p-1">
          {models.map((model) => (
            <button
              type="button"
              key={`${model.model_type}/${model.model}`}
              className={cn(
                'flex h-8 w-full items-center rounded-lg px-2 text-start focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
                canUseCredential ? 'hover:bg-state-base-hover' : 'cursor-not-allowed opacity-50',
              )}
              disabled={!canUseCredential}
              onClick={() => {
                actionsRef.current?.close()
                modelCredentialDialog.openWithPayload({ type: 'known-model', provider, model })
              }}
            >
              <ModelIcon
                className="me-1 size-5 shrink-0"
                provider={provider}
                modelName={model.model}
              />
              <span
                className="grow truncate system-md-regular text-text-primary"
                title={model.model}
              >
                {model.model}
              </span>
            </button>
          ))}
        </div>
        {canCreate && (
          <button
            type="button"
            className="flex w-full items-center rounded-b-xl border-t border-t-divider-subtle p-3 system-xs-medium text-text-accent-light-mode-only focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            onClick={() => {
              actionsRef.current?.close()
              openNewModelForm()
            }}
          >
            <span aria-hidden="true" className="me-1 i-ri-add-line size-4" />
            {t(($) => $['modelProvider.auth.addNewModel'], { ns: 'modelProvider' })}
          </button>
        )}
      </PopoverContent>
    </Popover>
  )
}
