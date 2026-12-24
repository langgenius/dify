import type { PluginPayload } from '../types'
import type { FormRefObject, FormSchema } from '@/app/components/base/form/types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  DialogBody,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useForm, useSelector } from '@tanstack/react-form'
import { useMutation } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CopyFeedback } from '@/app/components/base/copy-feedback'
import AuthForm from '@/app/components/base/form/form-scenarios/auth'
import { FormTypeEnum } from '@/app/components/base/form/types'
import { toast } from '@/app/notifications'
import { ReadmeEntrance } from '../../readme-panel/entrance'
import {
  useDeletePluginOAuthCustomClientHook,
  useSetPluginOAuthCustomClientHook,
} from '../hooks/use-credential'
import { oauthClientMutationKey } from '../hooks/use-credential-saving'

type OAuthClientSettingsProps = {
  pluginPayload: PluginPayload
  editValues?: Record<string, unknown>
  disabled?: boolean
  schemas: FormSchema[]
  redirectUri?: string
  hasOriginalClientParams?: boolean
  onClose: () => void
  onRequestAuthorization?: () => void
  onUpdate?: () => void
  onClientTypeChange?: (type: 'default' | 'custom' | undefined) => void
}

export function OAuthClientSettingsDialogContent(props: OAuthClientSettingsProps) {
  return (
    <DialogContent>
      <OAuthClientSettingsSession {...props} />
    </DialogContent>
  )
}

function OAuthClientSettingsSession({
  pluginPayload,
  editValues,
  disabled,
  schemas,
  redirectUri,
  hasOriginalClientParams,
  onClose,
  onRequestAuthorization,
  onUpdate,
  onClientTypeChange,
}: OAuthClientSettingsProps) {
  const { t } = useTranslation(['common', 'plugin'])
  const formRef = useRef<FormRefObject>(null)
  const [savedValues] = useState(editValues)
  const defaultValues =
    savedValues ??
    Object.fromEntries(
      schemas.filter((schema) => schema.default).map((schema) => [schema.name, schema.default]),
    )
  const form = useForm({ defaultValues })
  const selectedClient = useSelector(form.store, (state) => state.values.__oauth_client__)
  const hasSystemClient = schemas.some(
    (schema) =>
      schema.name === '__oauth_client__' &&
      schema.type === FormTypeEnum.radio &&
      schema.options?.some((option) => option.value === 'default'),
  )
  const { mutateAsync: setPluginOAuthCustomClient } =
    useSetPluginOAuthCustomClientHook(pluginPayload)
  const { mutateAsync: deletePluginOAuthCustomClient } =
    useDeletePluginOAuthCustomClientHook(pluginPayload)
  const finish = (clientType: 'default' | 'custom' | undefined) => {
    onClientTypeChange?.(clientType)
    toast.success(t(($) => $['api.actionSuccess'], { ns: 'common' }))
    onClose()
    onUpdate?.()
  }
  const saveClient = useMutation({
    mutationKey: oauthClientMutationKey(pluginPayload),
    mutationFn: ({
      clientType,
      clientParams,
    }: {
      clientType: 'default' | 'custom'
      clientParams: Record<string, unknown>
      authorize: boolean
    }) =>
      setPluginOAuthCustomClient({
        client_params: clientParams,
        enable_oauth_custom_client: clientType === 'custom',
      }),
    onSuccess: (_result, { clientType, authorize }) => {
      finish(clientType)
      if (authorize) onRequestAuthorization?.()
    },
  })
  const removeClient = useMutation({
    mutationKey: oauthClientMutationKey(pluginPayload),
    mutationFn: () => deletePluginOAuthCustomClient(),
    onSuccess: () => finish(hasSystemClient ? 'default' : undefined),
  })
  const isPending = saveClient.isPending || removeClient.isPending
  const handleSave = (authorize: boolean) => {
    if (isPending) return
    const result = formRef.current?.getFormValues({
      needCheckValidatedValues: true,
    })
    if (!result?.isCheckValidated) return
    const { __oauth_client__, ...clientParams } = result.values
    saveClient.mutate({
      clientType: __oauth_client__ === 'default' ? 'default' : 'custom',
      clientParams,
      authorize,
    })
  }
  const isDisabled = disabled || isPending
  const showRedirectInfo = !!redirectUri && selectedClient !== 'default'

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t(($) => $['auth.oauthClientSettings'], { ns: 'plugin' })}</DialogTitle>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      <DialogBody>
        {pluginPayload.detail && (
          <ReadmeEntrance pluginDetail={pluginPayload.detail} presentation="dialog" />
        )}
        {showRedirectInfo && !hasSystemClient && (
          <RedirectInfo
            className="mb-4"
            description={t(($) => $['auth.clientInfo'], { ns: 'plugin' })}
            redirectUri={redirectUri}
          />
        )}
        <AuthForm
          formFromProps={form}
          ref={formRef}
          savedValues={savedValues}
          formSchemas={schemas}
          defaultValues={defaultValues}
          disabled={disabled}
          renderAfterField={(schema) =>
            showRedirectInfo &&
            hasSystemClient &&
            schema.name === '__oauth_client__' && (
              <RedirectInfo
                description={t(($) => $['auth.customClientInfo'], { ns: 'plugin' })}
                redirectUri={redirectUri}
              />
            )
          }
        />
      </DialogBody>
      <DialogFooter>
        {selectedClient === 'custom' && hasOriginalClientParams && (
          <Button
            variant="secondary"
            className="me-auto text-components-button-destructive-secondary-text"
            disabled={isDisabled}
            onClick={() => {
              if (!isPending) removeClient.mutate()
            }}
          >
            {t(($) => $['operation.remove'], { ns: 'common' })}
          </Button>
        )}
        <DialogClose disabled={isPending} render={<Button variant="secondary" />}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </DialogClose>
        <div className="mx-1 h-4 w-px bg-divider-regular"></div>
        <Button onClick={() => handleSave(false)} disabled={isDisabled}>
          {t(($) => $['auth.saveOnly'], { ns: 'plugin' })}
        </Button>
        <Button variant="primary" onClick={() => handleSave(true)} disabled={isDisabled}>
          {t(($) => $['auth.saveAndAuth'], { ns: 'plugin' })}
        </Button>
      </DialogFooter>
    </>
  )
}

function RedirectInfo({
  className,
  description,
  redirectUri,
}: {
  className?: string
  description: string
  redirectUri: string
}) {
  return (
    <div
      className={cn(
        'flex rounded-xl bg-background-section-burn p-4 text-text-secondary',
        className,
      )}
    >
      <div className="me-3 flex size-9 shrink-0 items-center justify-center rounded-lg border-[0.5px] border-components-card-border bg-components-card-bg shadow-lg">
        <span aria-hidden className="i-ri-information-2-fill size-5 text-text-accent" />
      </div>
      <div className="min-w-0 grow">
        <div className="mb-1.5 system-sm-regular">{description}</div>
        <div className="flex w-full py-0.5 system-sm-medium">
          <div className="min-w-0 grow wrap-break-word break-all">{redirectUri}</div>
          <CopyFeedback content={redirectUri} className="shrink-0" />
        </div>
      </div>
    </div>
  )
}
