'use client'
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
import { useId } from 'react'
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
  open?: boolean
  onClose: () => void
  createType: SupportedCreationMethods
  builder?: TriggerSubscriptionBuilder
}

export const CommonCreateModal = ({ open = true, onClose, createType, builder }: Props) => {
  return (
    <Dialog open={open} onOpenChange={(nextOpen) => !nextOpen && onClose()} disablePointerDismissal>
      <DialogContent
        backdropProps={{ forceRender: true }}
        className={cn(
          'max-h-[80dvh] min-h-[min(22.5rem,calc(100dvh-2rem))]',
          createType === SupportedCreationMethods.MANUAL && 'w-160',
        )}
      >
        <CommonCreateModalContent createType={createType} builder={builder} onClose={onClose} />
      </DialogContent>
    </Dialog>
  )
}

function CommonCreateModalContent({ onClose, createType, builder }: Omit<Props, 'open'>) {
  const { t } = useTranslation(['common', 'pluginTrigger'])
  const formId = useId()

  const {
    currentStep,
    subscriptionBuilder,
    isVerifyingCredentials,
    isBuilding,
    verifyErrors,
    detail,
    manualPropertiesSchema,
    autoCommonParametersSchema,
    apiKeyCredentialsSchema,
    logData,
    confirmButtonText,
    handleVerify,
    handleCreate,
    handleManualPropertiesChange,
  } = useCommonModalState({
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
            formId={formId}
            apiKeyCredentialsSchema={apiKeyCredentialsSchema}
            errors={verifyErrors}
            onVerify={handleVerify}
          />
        )}

        {isConfigurationStep && (
          <ConfigurationStepContent
            formId={formId}
            createType={createType}
            subscriptionBuilder={subscriptionBuilder}
            autoCommonParametersSchema={autoCommonParametersSchema}
            manualPropertiesSchema={manualPropertiesSchema}
            onManualPropertiesChange={handleManualPropertiesChange}
            onCreate={handleCreate}
            logs={logData?.logs || []}
            pluginId={detail?.plugin_id || ''}
            pluginName={detail?.name || ''}
            provider={detail?.provider || ''}
          />
        )}
      </DialogBody>

      <DialogFooter>
        <Button disabled={isDisabled} onClick={onClose}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </Button>
        <Button
          type="submit"
          form={formId}
          variant="primary"
          disabled={isDisabled}
          data-testid="modal-confirm"
        >
          {confirmButtonText}
        </Button>
      </DialogFooter>
      {isVerifyStep && <EncryptedBottom />}
    </>
  )
}
