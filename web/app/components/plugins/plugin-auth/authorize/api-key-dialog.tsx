import type { Credential, PluginPayload } from '../types'
import type { FormRefObject, FormSchema } from '@/app/components/base/form/types'
import type { CredentialPermission } from '@/models/permission'
import { Button } from '@langgenius/dify-ui/button'
import {
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { EncryptedBottom } from '@/app/components/base/encrypted-bottom'
import AuthForm from '@/app/components/base/form/form-scenarios/auth'
import { FormTypeEnum } from '@/app/components/base/form/types'
import { LoadError } from '@/app/components/base/load-error'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { PermissionLevel } from '@/models/permission'
import { pluginCredentialSchemaQueryOptions } from '@/service/plugin-credential-queries'
import { ReadmeEntrance } from '../../readme-panel/entrance'
import { useAddPluginCredentialHook, useUpdatePluginCredentialHook } from '../hooks/use-credential'
import { saveApiKeyMutationKey } from '../hooks/use-credential-saving'
import { AuthCategory, CredentialTypeEnum } from '../types'
import { DeleteCredentialDialog } from './delete-credential-dialog'
import PermissionSelector from './permission-selector'

export type EditedApiKey = Pick<Credential, 'id' | 'name' | 'credentials'>

type ApiKeyDialogContentProps = {
  pluginPayload: PluginPayload
  /** The credential to edit. Without it, saving creates one. */
  credential?: EditedApiKey
  /** Replaces the schema of providers that have no schema endpoint. */
  formSchemas?: FormSchema[]
  defaultVisibility?: CredentialPermission
  disabled?: boolean
  onClose: () => void
  /** Runs after the dialog closes on a saved or removed credential. */
  onUpdate?: () => void
  /** The dialog stays pending until this settles. */
  onCreated?: (credentialId?: string) => Promise<void>
  /** Replaces the built-in removal of the edited credential. */
  onRemove?: () => void
}

export function ApiKeyDialogContent(props: ApiKeyDialogContentProps) {
  return (
    <DialogContent className="w-160">
      <ApiKeySession key={props.credential?.id} {...props} />
    </DialogContent>
  )
}

function ApiKeySession({
  pluginPayload,
  credential,
  formSchemas,
  defaultVisibility = PermissionLevel.allTeamMembers,
  disabled,
  onClose,
  onUpdate,
  onCreated,
  onRemove,
}: ApiKeyDialogContentProps) {
  const { t } = useTranslation(['common', 'plugin'])
  const formRef = useRef<FormRefObject>(null)
  const [visibility, setVisibility] = useState(defaultVisibility)
  const schemaQuery = useQuery(
    pluginCredentialSchemaQueryOptions(pluginPayload, CredentialTypeEnum.API_KEY),
  )
  const schemas = formSchemas ?? schemaQuery.data
  const hasLoadError = !schemas && schemaQuery.errorUpdateCount > 0
  const { mutateAsync: addCredential } = useAddPluginCredentialHook(pluginPayload)
  const { mutateAsync: updateCredential } = useUpdatePluginCredentialHook(pluginPayload)
  const saveApiKey = useMutation({
    mutationKey: saveApiKeyMutationKey(pluginPayload),
    mutationFn: async ({
      name,
      credentials,
    }: {
      name: string
      credentials: Record<string, unknown>
    }) => {
      if (credential) {
        await updateCredential({ credential_id: credential.id, name, credentials })
        return
      }
      const result = await addCredential({
        type: CredentialTypeEnum.API_KEY,
        name,
        credentials,
        visibility,
      })
      await onCreated?.(
        'id' in result && typeof result.id === 'string' && result.id ? result.id : undefined,
      )
    },
    onSuccess: () => {
      onClose()
      onUpdate?.()
    },
  })
  const isDisabled = disabled || saveApiKey.isPending
  const handleSave = () => {
    if (saveApiKey.isPending) return
    const form = formRef.current?.getFormValues({
      needCheckValidatedValues: true,
    })
    if (!form?.isCheckValidated) return
    const { __name__, ...credentials } = form.values
    saveApiKey.mutate({ name: __name__ || '', credentials })
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t(($) => $['auth.useApiAuth'], { ns: 'plugin' })}</DialogTitle>
        {pluginPayload.category !== AuthCategory.datasource && (
          <DialogDescription>
            {t(($) => $['auth.useApiAuthDesc'], { ns: 'plugin' })}
          </DialogDescription>
        )}
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      <DialogBody>
        {pluginPayload.detail && (
          <ReadmeEntrance pluginDetail={pluginPayload.detail} presentation="dialog" />
        )}
        {hasLoadError && (
          <LoadError
            variant="inline"
            className="h-40"
            isRetrying={schemaQuery.isFetching}
            onRetry={() => void schemaQuery.refetch()}
          />
        )}
        {!schemas && !hasLoadError && (
          <div className="flex h-40 items-center justify-center">
            <LoadingPlaceholder />
          </div>
        )}
        {schemas && (
          <>
            <AuthForm
              ref={formRef}
              savedValues={credential?.credentials}
              formSchemas={[
                {
                  type: FormTypeEnum.textInput,
                  name: '__name__',
                  label: t(($) => $['auth.authorizationName'], { ns: 'plugin' }),
                  required: false,
                },
                ...schemas,
              ]}
              defaultValues={
                credential
                  ? { ...credential.credentials, __name__: credential.name }
                  : Object.fromEntries(
                      schemas
                        .filter((schema) => schema.default)
                        .map((schema) => [schema.name, schema.default]),
                    )
              }
              disabled={disabled}
            />
            {!credential && (
              <div className="mt-4 px-1">
                <div className="mb-1 system-sm-semibold text-text-secondary">
                  {t(($) => $['auth.whoCanUse'], { ns: 'plugin' })}
                </div>
                <PermissionSelector
                  disabled={disabled}
                  permission={visibility}
                  onChange={setVisibility}
                />
              </div>
            )}
          </>
        )}
        {saveApiKey.isError && (
          <p role="alert" className="system-sm-regular text-text-destructive">
            {t(($) => $['api.actionFailed'], { ns: 'common' })}
          </p>
        )}
      </DialogBody>
      <DialogFooter>
        {credential && (
          <>
            {onRemove ? (
              <Button variant="primary" onClick={onRemove} disabled={isDisabled}>
                {t(($) => $['operation.remove'], { ns: 'common' })}
              </Button>
            ) : (
              <DeleteCredentialDialog
                pluginPayload={pluginPayload}
                credentialId={credential.id}
                disabled={!!isDisabled}
                onDeleted={() => {
                  onClose()
                  onUpdate?.()
                }}
              />
            )}
            <div className="mx-1 h-4 w-px bg-divider-regular"></div>
          </>
        )}
        <DialogClose disabled={saveApiKey.isPending} render={<Button />}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </DialogClose>
        {!hasLoadError && (
          <Button variant="primary" onClick={handleSave} disabled={isDisabled || !schemas}>
            {t(($) => $['operation.save'], { ns: 'common' })}
          </Button>
        )}
      </DialogFooter>
      <EncryptedBottom />
    </>
  )
}
