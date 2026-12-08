import type { PluginPayload } from '../types'
import type { FormSchema } from '@/app/components/base/schema-form/types'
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
import { Form } from '@langgenius/dify-ui/form'
import { memo, useCallback, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CopyFeedback } from '@/app/components/base/copy-feedback'
import { SchemaFormFields } from '@/app/components/base/schema-form/schema-fields'
import { FormTypeEnum } from '@/app/components/base/schema-form/types'
import { useSchemaFormValues } from '@/app/components/base/schema-form/use-schema-form-values'
import { toast } from '@/app/notifications'
import { ReadmeEntrance } from '../../readme-panel/entrance'
import {
  useDeletePluginOAuthCustomClientHook,
  useSetPluginOAuthCustomClientHook,
} from '../hooks/use-credential'

type OAuthClientSettingsProps = {
  pluginPayload: PluginPayload
  open?: boolean
  onOpenChange?: (open: boolean) => void
  onClose?: () => void
  editValues?: Record<string, unknown>
  disabled?: boolean
  schemas: FormSchema[]
  redirectUri?: string
  onRequestAuthorization?: () => Promise<void> | void
  hasOriginalClientParams?: boolean
  onUpdate?: () => void
  onClientTypeChange?: (type: 'default' | 'custom' | undefined) => void
}
const OAuthClientSettings = ({
  pluginPayload,
  open = true,
  onOpenChange,
  onClose,
  editValues,
  disabled,
  schemas,
  redirectUri,
  onRequestAuthorization,
  hasOriginalClientParams,
  onUpdate,
  onClientTypeChange,
}: OAuthClientSettingsProps) => {
  const { t } = useTranslation(['common', 'plugin'])
  const formId = useId()
  const [doingAction, setDoingAction] = useState(false)
  const doingActionRef = useRef(doingAction)
  const submitActionRef = useRef<'save' | 'saveAndAuth'>('save')
  const handleSetDoingAction = useCallback((value: boolean) => {
    doingActionRef.current = value
    setDoingAction(value)
  }, [])
  const handleOpenChange = useCallback(
    (nextOpen: boolean) => {
      onOpenChange?.(nextOpen)
      if (!nextOpen) onClose?.()
    },
    [onClose, onOpenChange],
  )
  const { values, handleValueChange, getSubmitValues } = useSchemaFormValues(schemas, editValues)
  const { mutateAsync: setPluginOAuthCustomClient } =
    useSetPluginOAuthCustomClientHook(pluginPayload)

  const handleConfirm = useCallback(async () => {
    if (doingActionRef.current) return false

    try {
      const { __oauth_client__, ...restValues } = getSubmitValues({ maskPristineSecrets: true })

      handleSetDoingAction(true)
      await setPluginOAuthCustomClient({
        client_params: restValues,
        enable_oauth_custom_client: __oauth_client__ === 'custom',
      })
      onClientTypeChange?.(__oauth_client__ === 'default' ? 'default' : 'custom')
      toast.success(t(($) => $['api.actionSuccess'], { ns: 'common' }))

      onOpenChange?.(false)
      onClose?.()
      onUpdate?.()
      return true
    } finally {
      handleSetDoingAction(false)
    }
  }, [
    getSubmitValues,
    onClose,
    onOpenChange,
    onUpdate,
    onClientTypeChange,
    setPluginOAuthCustomClient,
    t,
    handleSetDoingAction,
  ])

  const handleConfirmAndAuthorize = useCallback(async () => {
    try {
      const isSaved = await handleConfirm()
      if (isSaved) await onRequestAuthorization?.()
    } catch {
      // The mutation cache reports the save error. Keep settings open and stop
      // before opening the permission dialog.
    }
  }, [handleConfirm, onRequestAuthorization])

  const { mutateAsync: deletePluginOAuthCustomClient } =
    useDeletePluginOAuthCustomClientHook(pluginPayload)
  const handleRemove = useCallback(async () => {
    if (doingActionRef.current) return

    try {
      handleSetDoingAction(true)
      await deletePluginOAuthCustomClient()
      onClientTypeChange?.(
        schemas.some((schema) => schema.name === '__oauth_client__') ? 'default' : undefined,
      )
      toast.success(t(($) => $['api.actionSuccess'], { ns: 'common' }))
      onOpenChange?.(false)
      onClose?.()
      onUpdate?.()
    } finally {
      handleSetDoingAction(false)
    }
  }, [
    onUpdate,
    onClientTypeChange,
    schemas,
    deletePluginOAuthCustomClient,
    t,
    handleSetDoingAction,
    onClose,
    onOpenChange,
  ])

  const __oauth_client__ = values.__oauth_client__
  const isDisabled = disabled || doingAction
  const hasSystemClient = schemas.some(
    (schema) =>
      schema.name === '__oauth_client__' &&
      schema.type === FormTypeEnum.radio &&
      schema.options?.some((option) => option.value === 'default'),
  )
  const redirectInfo = redirectUri && __oauth_client__ !== 'default' && (
    <div
      className={cn(
        'flex rounded-xl bg-background-section-burn p-4 text-text-secondary',
        !hasSystemClient && 'mb-4',
      )}
    >
      <div className="me-3 flex size-9 shrink-0 items-center justify-center rounded-lg border-[0.5px] border-components-card-border bg-components-card-bg shadow-lg">
        <span aria-hidden className="i-ri-information-2-fill size-5 text-text-accent" />
      </div>
      <div className="min-w-0 grow">
        <div className="mb-1.5 system-sm-regular">
          {hasSystemClient
            ? t(($) => $['auth.customClientInfo'], { ns: 'plugin' })
            : t(($) => $['auth.clientInfo'], { ns: 'plugin' })}
        </div>
        <div className="flex w-full py-0.5 system-sm-medium">
          <div className="min-w-0 grow wrap-break-word break-all">{redirectUri}</div>
          <CopyFeedback content={redirectUri} className="shrink-0" />
        </div>
      </div>
    </div>
  )

  return (
    <Dialog open={open} disablePointerDismissal onOpenChange={handleOpenChange}>
      <DialogContent backdropProps={{ forceRender: true }}>
        <DialogHeader>
          <DialogTitle>{t(($) => $['auth.oauthClientSettings'], { ns: 'plugin' })}</DialogTitle>
          <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
        </DialogHeader>
        <DialogBody>
          {pluginPayload.detail && (
            <ReadmeEntrance pluginDetail={pluginPayload.detail} presentation="dialog" />
          )}
          {!hasSystemClient && redirectInfo}
          <Form
            id={formId}
            className="space-y-4"
            onFormSubmit={() => {
              const action = submitActionRef.current
              submitActionRef.current = 'save'
              if (action === 'saveAndAuth') void handleConfirmAndAuthorize()
              else void handleConfirm()
            }}
          >
            <SchemaFormFields
              schemas={schemas}
              values={values}
              onValueChange={handleValueChange}
              disabled={disabled}
              labelClassName="h-6 mb-1"
              renderAfterField={(schema) =>
                schema.name === '__oauth_client__' && hasSystemClient ? redirectInfo : null
              }
            />
          </Form>
        </DialogBody>
        <DialogFooter>
          {__oauth_client__ === 'custom' && hasOriginalClientParams && (
            <Button
              variant="secondary"
              className="me-auto text-components-button-destructive-secondary-text"
              disabled={isDisabled || !editValues}
              onClick={handleRemove}
            >
              {t(($) => $['operation.remove'], { ns: 'common' })}
            </Button>
          )}
          <Button variant="secondary" onClick={() => handleOpenChange(false)} disabled={isDisabled}>
            {t(($) => $['operation.cancel'], { ns: 'common' })}
          </Button>
          <div className="mx-1 h-4 w-px bg-divider-regular"></div>
          <Button
            type="submit"
            form={formId}
            onClick={() => {
              submitActionRef.current = 'save'
            }}
            disabled={isDisabled}
          >
            {t(($) => $['auth.saveOnly'], { ns: 'plugin' })}
          </Button>
          <Button
            type="submit"
            form={formId}
            variant="primary"
            onClick={() => {
              submitActionRef.current = 'saveAndAuth'
            }}
            disabled={isDisabled}
          >
            {t(($) => $['auth.saveAndAuth'], { ns: 'plugin' })}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export default memo(OAuthClientSettings)
