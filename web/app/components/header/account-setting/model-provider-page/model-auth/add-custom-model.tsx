import type { ModelProvider } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { useLazyModelProviderDetail } from '../hooks'
import ModelIcon from '../model-icon'
import { modelCredentialDialog, preloadModelCredentialDialog } from '../model-modal/handle'
import { getCanAddedModels } from './hooks/get-custom-models'

const openNewModelForm = (provider: ModelProvider) =>
  modelCredentialDialog.openWithPayload({ type: 'new-model', provider })

/** Loads the provider when pressed, then lists the models it can add or opens an empty form. */
export default function AddCustomModel({ providerName }: { providerName: string }) {
  const { t } = useTranslation(['modelProvider', 'plugin'])
  const [isMenuOpen, setIsMenuOpen] = useState(false)
  const {
    providerDetail: provider,
    loadProviderDetail,
    isLoadingProviderDetail,
  } = useLazyModelProviderDetail(providerName)
  const { canUseCredential, canCreateCredential } = useCredentialPermissions()
  const models = provider ? getCanAddedModels(provider) : []
  const canCreate = canCreateCredential && provider?.allow_custom_token !== false
  const isBlocked =
    provider && !models.length ? !canCreate : !canUseCredential && !canCreateCredential
  const handleOpenChange = async (open: boolean) => {
    if (!open) {
      setIsMenuOpen(false)
      return
    }
    const detail = provider ?? (await loadProviderDetail())
    if (!detail) return
    if (getCanAddedModels(detail).length) setIsMenuOpen(true)
    else if (canCreateCredential && detail.allow_custom_token !== false) openNewModelForm(detail)
  }

  return (
    <Popover open={isMenuOpen} onOpenChange={(open) => void handleOpenChange(open)}>
      <Tooltip disabled={!isBlocked}>
        <TooltipTrigger
          render={
            <PopoverTrigger
              onPointerEnter={preloadModelCredentialDialog}
              onFocus={preloadModelCredentialDialog}
              render={
                <Button
                  variant="ghost"
                  size="sm"
                  loading={!provider && isLoadingProviderDetail}
                  disabled={isBlocked}
                  focusableWhenDisabled
                  className="text-text-tertiary data-popup-open:bg-components-button-ghost-bg-hover"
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
      {provider && (
        <PopoverContent align="end" sideOffset={4} className="w-80 bg-components-panel-bg-blur">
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
                  setIsMenuOpen(false)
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
                setIsMenuOpen(false)
                openNewModelForm(provider)
              }}
            >
              <span aria-hidden="true" className="me-1 i-ri-add-line size-4" />
              {t(($) => $['modelProvider.auth.addNewModel'], { ns: 'modelProvider' })}
            </button>
          )}
        </PopoverContent>
      )}
    </Popover>
  )
}
