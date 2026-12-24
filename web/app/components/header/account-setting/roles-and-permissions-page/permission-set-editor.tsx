import type {
  AccessPolicy,
  RbacResourceType,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { EditorRefs } from './editor-sheet'
import type { NameFieldsValue } from './name-fields'
import { Button } from '@langgenius/dify-ui/button'
import { Form } from '@langgenius/dify-ui/form'
import {
  SheetBody,
  SheetClose,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { useMutation } from '@tanstack/react-query'
import { useImperativeHandle, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { consoleQuery } from '@/service/console'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import { NameFields } from './name-fields'
import { PermissionChanges } from './permission-changes'
import { getPermissionChanges } from './permission-diff'
import { SetPermissions } from './permission-set-permissions'
import { SettingsBoundary } from './settings-boundary'

/** The permission set to edit, or none to create one for the resource type. */
export type PermissionSetEditorTarget = {
  resourceType: RbacResourceType
  policy?: AccessPolicy
}

const EMPTY_KEYS: readonly string[] = []

export function PermissionSetEditor({
  resourceType,
  policy,
  closeStateRef,
  initialFocusRef,
  onSaved,
}: PermissionSetEditorTarget & EditorRefs & { onSaved: () => void }) {
  const { t } = useTranslation(['common', 'permission'])
  const savedKeys = policy?.permission_keys ?? EMPTY_KEYS
  const [fields, setFields] = useState<NameFieldsValue>({
    name: policy?.name ?? '',
    description: policy?.description ?? '',
  })
  const [keys, setKeys] = useState<ReadonlySet<string>>(() => new Set(savedKeys))
  const accessPolicies = consoleQuery.workspaces.current.rbac.accessPolicies
  const createSet = useMutation(
    accessPolicies.post.mutationOptions({ meta: { errorToast: false } }),
  )
  const updateSet = useMutation(
    accessPolicies.byPolicyId.put.mutationOptions({ meta: { errorToast: false } }),
  )
  const errorMessage = useRequestErrorMessage(createSet.error ?? updateSet.error)
  const isSaving = createSet.isPending || updateSet.isPending
  const changes = getPermissionChanges(savedKeys, keys)
  const isDirty =
    changes.length > 0 ||
    fields.name !== (policy?.name ?? '') ||
    fields.description !== (policy?.description ?? '')
  useImperativeHandle(closeStateRef, () => ({ isDirty, isSaving }), [isDirty, isSaving])

  const save = () => {
    if (isSaving) return
    const body = {
      name: fields.name.trim(),
      description: fields.description.trim(),
      permission_keys: [...keys],
    }
    if (policy)
      updateSet.mutate({ params: { policy_id: policy.id }, body }, { onSuccess: () => onSaved() })
    else
      createSet.mutate(
        { body: { ...body, resource_type: resourceType } },
        { onSuccess: () => onSaved() },
      )
  }

  return (
    <Form className="contents" onFormSubmit={save}>
      <SheetHeader>
        <SheetTitle>
          {policy
            ? policy.name
            : t(($) => $[`permissionSet.modal.create.${resourceType}.title`], { ns: 'permission' })}
        </SheetTitle>
        <SheetDescription>
          {t(($) => $[`permissionSet.scope.${resourceType}`], { ns: 'permission' })}
        </SheetDescription>
        <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </SheetHeader>
      <SheetBody className="flex flex-col gap-4">
        <NameFields
          nameInputRef={policy ? undefined : initialFocusRef}
          value={fields}
          onValueChange={setFields}
          label={t(($) => $['permissionSet.nameLabel'], { ns: 'permission' })}
          placeholder={t(($) => $['permissionSet.namePlaceholder'], { ns: 'permission' })}
          descriptionPlaceholder={t(($) => $['permissionSet.descriptionPlaceholder'], {
            ns: 'permission',
          })}
        />
        <SettingsBoundary fallback={<LoadingPlaceholder className="py-10" />}>
          <SetPermissions
            resourceType={resourceType}
            isNew={!policy}
            keys={keys}
            onKeysChange={setKeys}
          />
        </SettingsBoundary>
      </SheetBody>
      <SheetFooter>
        {errorMessage ? (
          <p role="alert" className="me-auto system-xs-regular text-text-destructive">
            {errorMessage}
          </p>
        ) : (
          policy &&
          changes.length > 0 && (
            <PermissionChanges
              changes={changes}
              impact={t(($) => $['changes.affectedResources'], { ns: 'permission' })}
            />
          )
        )}
        <SheetClose render={<Button />} disabled={isSaving}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </SheetClose>
        <Button type="submit" variant="primary" disabled={policy && !isDirty} loading={isSaving}>
          {policy
            ? t(($) => $['operation.save'], { ns: 'common' })
            : t(($) => $['operation.create'], { ns: 'common' })}
        </Button>
      </SheetFooter>
    </Form>
  )
}
