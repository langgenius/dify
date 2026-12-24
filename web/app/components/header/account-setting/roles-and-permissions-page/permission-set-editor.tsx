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
import { useMutation, useSuspenseQuery } from '@tanstack/react-query'
import { useImperativeHandle, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import { getAccessLevels } from './access-levels'
import { NameFields } from './name-fields'
import { PermissionChanges } from './permission-changes'
import { getPermissionChanges } from './permission-diff'
import { PermissionSections } from './permission-editor'
import { permissionSetListOptions } from './queries'
import { SettingsBoundary } from './settings-boundary'
import { StartFromSelect } from './start-from-select'

/** The permission set to open, or none to create one for the resource type. */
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
  const isReadOnly = policy?.is_builtin ?? false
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
          {isReadOnly
            ? [policy?.description, t(($) => $['permissionSet.builtinHint'], { ns: 'permission' })]
                .filter(Boolean)
                .join(' ')
            : t(($) => $[`permissionSet.scope.${resourceType}`], { ns: 'permission' })}
        </SheetDescription>
        <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </SheetHeader>
      <SheetBody className="flex flex-col gap-4">
        {!isReadOnly && (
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
        )}
        <SettingsBoundary fallback={<LoadingPlaceholder className="py-10" />}>
          <SetPermissions
            resourceType={resourceType}
            isNew={!policy}
            keys={keys}
            onKeysChange={isReadOnly ? undefined : setKeys}
          />
        </SettingsBoundary>
      </SheetBody>
      {!isReadOnly && (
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
      )}
    </Form>
  )
}

function SetPermissions({
  resourceType,
  isNew,
  keys,
  onKeysChange,
}: {
  resourceType: RbacResourceType
  isNew: boolean
  keys: ReadonlySet<string>
  onKeysChange?: (keys: ReadonlySet<string>) => void
}) {
  const language = getAccessControlTemplateLanguage(useLocale())
  const { data } = useSuspenseQuery(permissionSetListOptions(resourceType, language))
  const { data: catalog } = useSuspenseQuery(
    consoleQuery.workspaces.current.rbac.rolePermissions.catalog[resourceType].get.queryOptions({
      input: {},
    }),
  )
  const permissions = catalog.groups?.flatMap((group) => group.permissions ?? []) ?? []
  const matrix = data.items ?? []

  return (
    <>
      {isNew && onKeysChange && (
        <StartFromSelect
          options={matrix.flatMap(({ policy }) => (policy ? [policy] : []))}
          onSelect={(policy) => onKeysChange(new Set(policy?.permission_keys))}
        />
      )}
      <PermissionSections
        permissions={permissions}
        grantableKeys={new Set(permissions.map(({ key }) => key))}
        resourceType={resourceType}
        levels={getAccessLevels(resourceType, matrix)}
        keys={keys}
        onKeysChange={onKeysChange}
        className="rounded-xl border border-divider-regular px-2 py-3"
      />
    </>
  )
}
