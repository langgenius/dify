import type { TriggerPlugin } from '../types'
import type { TriggerSubscriptionBuilder } from '@/app/components/workflow/block-selector/types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useTranslation } from 'react-i18next'
import { EncryptedBottom } from '@/app/components/base/encrypted-bottom'
import { SupportedCreationMethods } from '@/app/components/plugins/types'
import { ConfigurationStepContent, MultiSteps, VerifyStepContent } from './components/modal-steps'
import {
  ApiKeyStep,
  MODAL_TITLE_KEY_MAP,
  useCommonModalState,
} from './hooks/use-common-modal-state'

type Props = {
  plugin: TriggerPlugin
  open?: boolean
  onClose: () => void
  createType: SupportedCreationMethods
  builder?: TriggerSubscriptionBuilder
}

export const CommonCreateModal = ({ plugin, open = true, onClose, createType, builder }: Props) => {
  return (
    <Dialog open={open} onOpenChange={(nextOpen) => !nextOpen && onClose()} disablePointerDismissal>
      <DialogContent
        className={cn(
          'max-h-[80dvh] min-h-[min(22.5rem,calc(100dvh-2rem))]',
          createType === SupportedCreationMethods.MANUAL && 'w-160',
        )}
      >
        <CommonCreateModalContent
          plugin={plugin}
          createType={createType}
          builder={builder}
          onClose={onClose}
        />
      </DialogContent>
    </Dialog>
  )
}

function CommonCreateModalContent({ plugin, onClose, createType, builder }: Omit<Props, 'open'>) {
  const { t } = useTranslation(['common', 'pluginTrigger'])

  const {
    currentStep,
    subscriptionBuilder,
    isVerifyingCredentials,
    isBuilding,
    formRefs,
    manualPropertiesSchema,
    autoCommonParametersSchema,
    apiKeyCredentialsSchema,
    logData,
    confirmButtonText,
    handleConfirm,
    handleManualPropertiesChange,
    handleApiKeyCredentialsChange,
  } = useCommonModalState({
    plugin,
    createType,
    builder,
    onClose,
  })

  const isApiKeyType = createType === SupportedCreationMethods.APIKEY
  const isVerifyStep = currentStep === ApiKeyStep.Verify
  const isConfigurationStep = currentStep === ApiKeyStep.Configuration
  const isDisabled = isVerifyingCredentials || isBuilding

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {t(($) => $[MODAL_TITLE_KEY_MAP[createType]], { ns: 'pluginTrigger' })}
        </DialogTitle>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>

      <DialogBody>
        {isApiKeyType && <MultiSteps currentStep={currentStep} />}

        {isVerifyStep && (
          <VerifyStepContent
            apiKeyCredentialsSchema={apiKeyCredentialsSchema}
            apiKeyCredentialsFormRef={formRefs.apiKeyCredentialsFormRef}
            onChange={handleApiKeyCredentialsChange}
          />
        )}

        {isConfigurationStep && (
          <ConfigurationStepContent
            createType={createType}
            subscriptionBuilder={subscriptionBuilder}
            subscriptionFormRef={formRefs.subscriptionFormRef}
            autoCommonParametersSchema={autoCommonParametersSchema}
            autoCommonParametersFormRef={formRefs.autoCommonParametersFormRef}
            manualPropertiesSchema={manualPropertiesSchema}
            manualPropertiesFormRef={formRefs.manualPropertiesFormRef}
            onManualPropertiesChange={handleManualPropertiesChange}
            logs={logData?.logs || []}
            pluginId={plugin.pluginId}
            pluginName={plugin.name}
            provider={plugin.provider}
          />
        )}
      </DialogBody>

      <DialogFooter>
        <Button disabled={isDisabled} onClick={onClose}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </Button>
        <Button
          variant="primary"
          disabled={isDisabled}
          data-testid="modal-confirm"
          onClick={handleConfirm}
        >
          {confirmButtonText}
        </Button>
      </DialogFooter>
      {isVerifyStep && <EncryptedBottom />}
    </>
  )
}
