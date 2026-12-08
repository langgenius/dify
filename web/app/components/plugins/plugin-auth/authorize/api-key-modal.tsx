import type { CredentialValue } from '@dify/contracts/api/console/workspaces/types.gen'
import type { DialogChangeEventDetails } from '@langgenius/dify-ui/dialog'
import type { PluginPayload } from '../types'
import type { PermissionProfile } from './permission-selector'
import type { FormSchema } from '@/app/components/base/form/types'
import type { SchemaFormValues } from '@/app/components/base/schema-form/types'
import type { CredentialPermission } from '@/models/permission'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Form } from '@langgenius/dify-ui/form'
import { memo, useCallback, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { EncryptedBottom } from '@/app/components/base/encrypted-bottom'
import { FormTypeEnum } from '@/app/components/base/form/types'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { SchemaFormFields } from '@/app/components/base/schema-form/schema-fields'
import { useSchemaFormValues } from '@/app/components/base/schema-form/use-schema-form-values'
import { PermissionLevel } from '@/models/permission'
import { ReadmeEntrance } from '../../readme-panel/entrance'
import {
  useAddPluginCredentialHook,
  useGetPluginCredentialSchemaHook,
  useUpdatePluginCredentialHook,
} from '../hooks/use-credential'
import { CredentialTypeEnum } from '../types'
import PermissionSelector from './permission-selector'

export type ApiKeyModalDataSource = {
  schemas: FormSchema[]
  isLoading?: boolean
  defaultName?: string
  defaultVisibility?: CredentialPermission
  permissionProfile?: PermissionProfile
  save: (values: {
    name: string
    credentialId?: string
    credentials: Record<string, CredentialValue>
    visibility: CredentialPermission
  }) => Promise<void | { credentialId: string }>
}

type ApiKeyModalCommonProps = {
  open?: boolean
  onOpenChange?: (open: boolean) => void
  onClose?: () => void
  editValues?: Record<string, unknown>
  onRemove?: () => void
  disabled?: boolean
  onUpdate?: () => void
  onCreated?: (credentialId: string) => void
  formSchemas?: FormSchema[]
}

type ApiKeyModalProps = ApiKeyModalCommonProps &
  (
    | { pluginPayload: PluginPayload; dataSource?: undefined }
    | { pluginPayload?: PluginPayload; dataSource: ApiKeyModalDataSource }
  )

const ApiKeyCredentialForm = ({
  formId,
  formSchemas,
  editValues,
  disabled,
  onSubmit,
}: {
  formId: string
  formSchemas: FormSchema[]
  editValues?: Record<string, unknown>
  disabled?: boolean
  onSubmit: (values: SchemaFormValues) => void
}) => {
  const { values, handleValueChange, getSubmitValues } = useSchemaFormValues(
    formSchemas,
    editValues,
  )

  return (
    <Form
      id={formId}
      className="space-y-4"
      onFormSubmit={() => {
        onSubmit(getSubmitValues({ maskPristineSecrets: true }))
      }}
    >
      <SchemaFormFields
        schemas={formSchemas}
        values={values}
        onValueChange={handleValueChange}
        disabled={disabled}
        labelClassName="h-6 mb-1"
      />
    </Form>
  )
}

const ApiKeyModalContent = ({
  pluginPayload,
  dataSource,
  open = true,
  onOpenChange,
  onClose,
  editValues,
  onRemove,
  disabled,
  onUpdate,
  onCreated,
}: ApiKeyModalCommonProps & {
  pluginPayload?: PluginPayload
  dataSource: ApiKeyModalDataSource
}) => {
  const { t } = useTranslation(['common', 'plugin'])
  const formId = useId()
  const [doingAction, setDoingAction] = useState(false)
  const [saveFailed, setSaveFailed] = useState(false)
  const doingActionRef = useRef(doingAction)
  const handleSetDoingAction = useCallback((value: boolean) => {
    doingActionRef.current = value
    setDoingAction(value)
  }, [])
  const { schemas: mergedData, isLoading } = dataSource
  const [permission, setPermission] = useState<CredentialPermission>(() => {
    if (editValues)
      return editValues.__visibility__ === PermissionLevel.onlyMe
        ? PermissionLevel.onlyMe
        : PermissionLevel.allTeamMembers
    return dataSource.defaultVisibility ?? PermissionLevel.allTeamMembers
  })
  const formSchemas = useMemo(() => {
    return [
      {
        type: FormTypeEnum.textInput,
        name: '__name__',
        label: t(($) => $['auth.authorizationName'], { ns: 'plugin' }),
        required: false,
        default: dataSource.defaultName,
      },
      ...mergedData,
    ]
  }, [mergedData, dataSource.defaultName, t])

  const handleConfirm = useCallback(
    async (values: SchemaFormValues) => {
      if (doingActionRef.current) return

      try {
        const {
          __name__,
          __credential_id__,
          __visibility__,
          __partial_member_list__,
          __created_by__,
          ...restValues
        } = values

        handleSetDoingAction(true)
        setSaveFailed(false)
        const result = await dataSource.save({
          credentials: restValues,
          credentialId: typeof __credential_id__ === 'string' ? __credential_id__ : undefined,
          name: typeof __name__ === 'string' ? __name__ : '',
          visibility: permission,
        })

        if (!editValues && !__credential_id__ && result?.credentialId)
          onCreated?.(result.credentialId)
        onOpenChange?.(false)
        onClose?.()
        onUpdate?.()
      } catch {
        setSaveFailed(true)
      } finally {
        handleSetDoingAction(false)
      }
    },
    [
      dataSource,
      editValues,
      onClose,
      onCreated,
      onOpenChange,
      onUpdate,
      handleSetDoingAction,
      permission,
    ],
  )

  const isDisabled = disabled || isLoading || doingAction
  const handleOpenChange = useCallback(
    (nextOpen: boolean, details?: DialogChangeEventDetails) => {
      if (!nextOpen && doingActionRef.current) {
        details?.cancel()
        return
      }
      onOpenChange?.(nextOpen)
      if (!nextOpen) onClose?.()
    },
    [onClose, onOpenChange],
  )

  return (
    <Dialog open={open} disablePointerDismissal onOpenChange={handleOpenChange}>
      <DialogContent backdropProps={{ forceRender: true }} className="w-160">
        <DialogHeader>
          <DialogTitle>{t(($) => $['auth.useApiAuth'], { ns: 'plugin' })}</DialogTitle>
          <DialogDescription>
            {t(($) => $['auth.useApiAuthDesc'], { ns: 'plugin' })}
          </DialogDescription>
          <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
        </DialogHeader>
        <DialogBody>
          {pluginPayload?.detail && (
            <ReadmeEntrance pluginDetail={pluginPayload.detail} presentation="dialog" />
          )}
          {isLoading && (
            <div className="flex h-40 items-center justify-center">
              <LoadingPlaceholder />
            </div>
          )}
          {!isLoading && !!mergedData.length && (
            <ApiKeyCredentialForm
              formId={formId}
              formSchemas={formSchemas}
              editValues={editValues}
              disabled={disabled}
              onSubmit={(values) => void handleConfirm(values)}
            />
          )}
          {!isLoading && !editValues && (
            <div className="mt-4 px-1">
              <div className="mb-1 system-sm-semibold text-text-secondary">
                {t(($) => $['auth.whoCanUse'], { ns: 'plugin' })}
              </div>
              <PermissionSelector
                disabled={disabled}
                permission={permission}
                onChange={setPermission}
                profile={dataSource.permissionProfile}
              />
            </div>
          )}
          {saveFailed && (
            <p role="alert" className="system-sm-regular text-text-destructive">
              {t(($) => $['api.actionFailed'], { ns: 'common' })}
            </p>
          )}
        </DialogBody>
        <DialogFooter>
          {editValues && (
            <>
              <Button variant="primary" onClick={onRemove} disabled={isDisabled}>
                {t(($) => $['operation.remove'], { ns: 'common' })}
              </Button>
              <div className="mx-1 h-4 w-px bg-divider-regular"></div>
            </>
          )}
          <Button onClick={() => handleOpenChange(false)} disabled={isDisabled}>
            {t(($) => $['operation.cancel'], { ns: 'common' })}
          </Button>
          <Button type="submit" form={formId} variant="primary" disabled={isDisabled}>
            {t(($) => $['operation.save'], { ns: 'common' })}
          </Button>
        </DialogFooter>
        <EncryptedBottom />
      </DialogContent>
    </Dialog>
  )
}

const WorkspaceApiKeyModal = ({
  pluginPayload,
  ...props
}: ApiKeyModalCommonProps & { pluginPayload: PluginPayload }) => {
  const { data = [], isLoading } = useGetPluginCredentialSchemaHook(
    pluginPayload,
    CredentialTypeEnum.API_KEY,
  )
  const { mutateAsync: addPluginCredential } = useAddPluginCredentialHook(pluginPayload)
  const { mutateAsync: updatePluginCredential } = useUpdatePluginCredentialHook(pluginPayload)

  return (
    <ApiKeyModalContent
      {...props}
      pluginPayload={pluginPayload}
      dataSource={{
        schemas: props.formSchemas?.length ? props.formSchemas : data,
        isLoading,
        save: async ({ name, credentialId, credentials, visibility }) => {
          if (props.editValues) {
            const id = credentialId ?? props.editValues.__credential_id__
            if (typeof id !== 'string') return Promise.reject(new Error('Missing credential ID'))
            await updatePluginCredential({ credentials, credential_id: id, name })
            return
          }
          await addPluginCredential({
            credentials,
            type: CredentialTypeEnum.API_KEY,
            name,
            visibility,
          })
        },
      }}
    />
  )
}

const ApiKeyModal = (props: ApiKeyModalProps) => {
  if (props.dataSource) return <ApiKeyModalContent {...props} dataSource={props.dataSource} />
  return <WorkspaceApiKeyModal {...props} pluginPayload={props.pluginPayload} />
}

export default memo(ApiKeyModal)
