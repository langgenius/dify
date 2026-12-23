import type { PopoverActions, PopoverProps } from '@langgenius/dify-ui/popover'
import type {
  ConfigurationMethodEnum,
  CustomConfigurationModelFixedFields,
  CustomModel,
  ModelProvider,
} from '@/app/components/header/account-setting/model-provider-page/declarations'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { memo, useCallback, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { ModelModalModeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import ModelIcon from '../model-icon'
import { modelCredentialDialog, preloadModelCredentialDialog } from '../model-modal/handle'
import { getCanAddedModels } from './hooks/get-custom-models'

type AddCustomModelProps = Pick<PopoverProps, 'open' | 'onOpenChange'> & {
  provider: ModelProvider
  configurationMethod: ConfigurationMethodEnum
  currentCustomConfigurationModelFixedFields?: CustomConfigurationModelFixedFields
}
const AddCustomModel = ({
  provider,
  configurationMethod,
  currentCustomConfigurationModelFixedFields,
  open: controlledOpen,
  onOpenChange,
}: AddCustomModelProps) => {
  const { t } = useTranslation(['common', 'plugin', 'modelProvider'])
  const actionsRef = useRef<PopoverActions>(null)
  const canAddedModels = getCanAddedModels(provider)
  const noModels = !canAddedModels.length
  const { canUseCredential, canCreateCredential } = useCredentialPermissions()
  const handleOpenModalForAddNewCustomModel = useCallback(() => {
    modelCredentialDialog.openWithPayload({
      provider,
      configurateMethod: configurationMethod,
      currentCustomConfigurationModelFixedFields,
      isModelCredential: true,
      mode: ModelModalModeEnum.configCustomModel,
    })
  }, [provider, configurationMethod, currentCustomConfigurationModelFixedFields])
  const handleOpenModalForAddCustomModelToModelList = useCallback(
    (model: CustomModel) => {
      modelCredentialDialog.openWithPayload({
        provider,
        configurateMethod: configurationMethod,
        currentCustomConfigurationModelFixedFields,
        isModelCredential: true,
        mode: ModelModalModeEnum.addCustomModelToModelList,
        model,
      })
    },
    [provider, configurationMethod, currentCustomConfigurationModelFixedFields],
  )
  const notAllowCustomCredential = provider.allow_custom_token === false
  const canPreload = noModels
    ? !notAllowCustomCredential && canCreateCredential
    : canUseCredential || (!notAllowCustomCredential && canCreateCredential)
  const renderTrigger = useCallback(
    (open?: boolean, onClick?: () => void) => {
      const disabled = noModels ? !canCreateCredential : !canUseCredential && !canCreateCredential
      const item = (
        <Button
          variant="ghost"
          size="sm"
          onClick={onClick}
          onPointerEnter={canPreload ? preloadModelCredentialDialog : undefined}
          onFocus={canPreload ? preloadModelCredentialDialog : undefined}
          className={cn(
            'text-text-tertiary',
            open && 'bg-components-button-ghost-bg-hover',
            notAllowCustomCredential && !!noModels && 'cursor-not-allowed opacity-50',
            disabled && 'cursor-not-allowed opacity-50',
          )}
        >
          <span className="i-ri-add-circle-fill size-3.5" />
          {t(($) => $['modelProvider.addModel'], { ns: 'modelProvider' })}
        </Button>
      )
      if ((notAllowCustomCredential && !!noModels) || disabled) {
        return (
          <Tooltip>
            <TooltipTrigger render={item} />
            <TooltipContent>
              {t(($) => $['auth.credentialUnavailable'], { ns: 'plugin' })}
            </TooltipContent>
          </Tooltip>
        )
      }
      return item
    },
    [canCreateCredential, canPreload, canUseCredential, t, notAllowCustomCredential, noModels],
  )

  if (noModels) {
    return renderTrigger(
      false,
      notAllowCustomCredential || !canCreateCredential
        ? undefined
        : handleOpenModalForAddNewCustomModel,
    )
  }

  return (
    <Popover
      open={controlledOpen}
      onOpenChange={(open, eventDetails) => {
        if (open && canPreload) preloadModelCredentialDialog()
        onOpenChange?.(open, eventDetails)
      }}
      actionsRef={actionsRef}
    >
      <PopoverTrigger
        nativeButton={false}
        render={(props, state) => (
          <div {...props} className={cn('inline-block', props.className)}>
            {renderTrigger(state.open)}
          </div>
        )}
      />
      <PopoverContent
        align="end"
        sideOffset={4}
        className="border-0 bg-transparent p-0 shadow-none backdrop-blur-none"
      >
        <div className="w-[320px] rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur shadow-lg">
          <div className="max-h-76 overflow-y-auto p-1">
            {canAddedModels.map((model) => (
              <button
                type="button"
                key={model.model}
                className={cn(
                  'flex h-8 w-full items-center rounded-lg px-2 text-start',
                  canUseCredential ? 'hover:bg-state-base-hover' : 'cursor-not-allowed opacity-50',
                )}
                disabled={!canUseCredential}
                onClick={() => {
                  if (!canUseCredential) return

                  actionsRef.current?.close()
                  handleOpenModalForAddCustomModelToModelList(model)
                }}
              >
                <ModelIcon
                  className="me-1 size-5 shrink-0"
                  provider={provider}
                  modelName={model.model}
                />
                <div
                  className="grow truncate system-md-regular text-text-primary"
                  title={model.model}
                >
                  {model.model}
                </div>
              </button>
            ))}
          </div>
          {!notAllowCustomCredential && canCreateCredential && (
            <button
              type="button"
              className="flex w-full items-center border-t border-t-divider-subtle p-3 system-xs-medium text-text-accent-light-mode-only"
              onClick={() => {
                actionsRef.current?.close()
                handleOpenModalForAddNewCustomModel()
              }}
            >
              <span className="me-1 i-ri-add-line size-4" />
              {t(($) => $['modelProvider.auth.addNewModel'], { ns: 'modelProvider' })}
            </button>
          )}
        </div>
      </PopoverContent>
    </Popover>
  )
}

export default memo(AddCustomModel)
