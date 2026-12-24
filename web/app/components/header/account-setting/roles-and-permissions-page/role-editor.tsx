import type { RbacRole } from '@dify/contracts/api/console/workspaces/types.gen'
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
import { useMutation, useQuery, useQueryClient, useSuspenseQuery } from '@tanstack/react-query'
import { useImperativeHandle, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import { getDefaultSetPermissions, RESOURCE_TYPES } from './access-levels'
import { FillPermissionsMenu } from './fill-permissions-menu'
import { NameFields } from './name-fields'
import { PermissionChanges } from './permission-changes'
import { getPermissionChanges } from './permission-diff'
import { PermissionEditor } from './permission-editor'
import { memberListOptions, permissionSetListOptions, roleListOptions } from './queries'
import { RoleDetails } from './role-details'
import { SettingsBoundary } from './settings-boundary'

/** The role to edit, or none to create one. */
export type RoleEditorTarget = { role?: RbacRole }

const EMPTY_KEYS: readonly string[] = []

export function RoleEditor({
  role,
  closeStateRef,
  initialFocusRef,
  onSaved,
}: RoleEditorTarget & EditorRefs & { onSaved: () => void }) {
  const { t } = useTranslation(['common', 'permission'])
  const savedKeys = role?.permission_keys ?? EMPTY_KEYS
  const [fields, setFields] = useState<NameFieldsValue>({
    name: role?.name ?? '',
    description: role?.description ?? '',
  })
  const [keys, setKeys] = useState<ReadonlySet<string>>(() => new Set(savedKeys))
  const roles = consoleQuery.workspaces.current.rbac.roles
  const createRole = useMutation(roles.post.mutationOptions({ meta: { errorToast: false } }))
  const updateRole = useMutation(
    roles.byRoleId.put.mutationOptions({ meta: { errorToast: false } }),
  )
  const language = getAccessControlTemplateLanguage(useLocale())
  const { data: memberList } = useQuery(memberListOptions(language))
  const members = role
    ? memberList?.accounts.filter((member) => member.roles?.some(({ id }) => id === role.id))
    : undefined
  const errorMessage = useRequestErrorMessage(createRole.error ?? updateRole.error)
  const isSaving = createRole.isPending || updateRole.isPending
  const changes = getPermissionChanges(savedKeys, keys)
  const isDirty =
    changes.length > 0 ||
    fields.name !== (role?.name ?? '') ||
    fields.description !== (role?.description ?? '')
  useImperativeHandle(closeStateRef, () => ({ isDirty, isSaving }), [isDirty, isSaving])

  const save = () => {
    if (isSaving) return
    const body = {
      name: fields.name.trim(),
      description: fields.description.trim(),
      permission_keys: [...keys],
    }
    if (role)
      updateRole.mutate({ params: { role_id: role.id }, body }, { onSuccess: () => onSaved() })
    else createRole.mutate({ body }, { onSuccess: () => onSaved() })
  }

  return (
    <Form className="contents" onFormSubmit={save}>
      <SheetHeader>
        <SheetTitle>
          {role ? role.name : t(($) => $['role.modal.create.title'], { ns: 'permission' })}
        </SheetTitle>
        <SheetDescription>
          {role
            ? t(($) => $['role.modal.edit.description'], { ns: 'permission' })
            : t(($) => $['role.modal.create.description'], { ns: 'permission' })}
        </SheetDescription>
        <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </SheetHeader>
      <SheetBody className="flex flex-col gap-4">
        <NameFields
          nameInputRef={role ? undefined : initialFocusRef}
          value={fields}
          onValueChange={setFields}
          label={t(($) => $['role.modal.nameLabel'], { ns: 'permission' })}
          placeholder={t(($) => $['role.modal.namePlaceholder'], { ns: 'permission' })}
          descriptionPlaceholder={t(($) => $['role.modal.descriptionPlaceholder'], {
            ns: 'permission',
          })}
        />
        {role ? (
          <RoleDetails role={role} keys={keys} onKeysChange={setKeys} />
        ) : (
          <SettingsBoundary fallback={<LoadingPlaceholder className="py-10" />}>
            <NewRolePermissions keys={keys} onKeysChange={setKeys} />
          </SettingsBoundary>
        )}
      </SheetBody>
      <SheetFooter>
        {errorMessage ? (
          <p role="alert" className="me-auto system-xs-regular text-text-destructive">
            {errorMessage}
          </p>
        ) : (
          role &&
          changes.length > 0 && (
            <PermissionChanges
              changes={changes}
              impact={
                members &&
                t(($) => $['changes.affectedMembers'], {
                  ns: 'permission',
                  count: members.length,
                })
              }
            />
          )
        )}
        <SheetClose render={<Button />} disabled={isSaving}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </SheetClose>
        <Button type="submit" variant="primary" disabled={role && !isDirty} loading={isSaving}>
          {role
            ? t(($) => $['operation.save'], { ns: 'common' })
            : t(($) => $['operation.create'], { ns: 'common' })}
        </Button>
      </SheetFooter>
    </Form>
  )
}

function NewRolePermissions({
  keys,
  onKeysChange,
}: {
  keys: ReadonlySet<string>
  onKeysChange: (keys: ReadonlySet<string>) => void
}) {
  const { t } = useTranslation(['permission'])
  const language = getAccessControlTemplateLanguage(useLocale())
  const client = useQueryClient()
  const { data } = useSuspenseQuery(roleListOptions(language))
  const roles = (data.data ?? []).filter((role) => role.role_tag !== 'owner')

  return (
    <>
      <div className="flex items-center justify-between gap-3">
        <h3 className="system-md-semibold text-text-primary">
          {t(($) => $['permissionSet.permissions'])}
        </h3>
        <FillPermissionsMenu
          sources={roles}
          hasSelection={keys.size > 0}
          onFill={(role) => {
            const defaultKeys = RESOURCE_TYPES.flatMap((resourceType) => {
              const sets = client.getQueryData(
                permissionSetListOptions(resourceType, language).queryKey,
              )
              return [...getDefaultSetPermissions(role.id, sets?.items ?? []).keys()]
            })
            onKeysChange(new Set([...(role.permission_keys ?? []), ...defaultKeys]))
          }}
        />
      </div>
      <PermissionEditor keys={keys} onKeysChange={onKeysChange} />
    </>
  )
}
