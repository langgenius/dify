import type { RbacRole } from '@dify/contracts/api/console/workspaces/types.gen'
import type { EditorRefs } from './editor-sheet'
import type { NameFieldsValue } from './name-fields'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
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
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { useMutation, useQuery, useQueryClient, useSuspenseQuery } from '@tanstack/react-query'
import { useImperativeHandle, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import { getAvatarInitial } from '@/utils/avatar'
import { getDefaultSetPermissions, RESOURCE_TYPES } from './access-levels'
import { NameFields } from './name-fields'
import { PermissionChanges } from './permission-changes'
import { getPermissionChanges } from './permission-diff'
import { PermissionEditor } from './permission-editor'
import { memberListOptions, permissionSetListOptions, roleListOptions } from './queries'
import { SettingsBoundary } from './settings-boundary'
import { StartFromSelect } from './start-from-select'

/** The role to open, or none to create one. */
export type RoleEditorTarget = { role?: RbacRole }

const EMPTY_KEYS: readonly string[] = []

export function RoleEditor({
  role,
  closeStateRef,
  initialFocusRef,
  onSaved,
}: RoleEditorTarget & EditorRefs & { onSaved: () => void }) {
  const { t } = useTranslation(['common', 'permission'])
  const isReadOnly = role?.is_builtin ?? false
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
          {isReadOnly
            ? [role?.description, t(($) => $['role.builtinHint'], { ns: 'permission' })]
                .filter(Boolean)
                .join(' ')
            : role
              ? t(($) => $['role.modal.edit.description'], { ns: 'permission' })
              : t(($) => $['role.modal.create.description'], { ns: 'permission' })}
        </SheetDescription>
        <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </SheetHeader>
      <SheetBody className="flex flex-col gap-4">
        {!isReadOnly && (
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
        )}
        {role ? (
          <Tabs defaultValue="permissions">
            <TabsList className="mb-3 border-b border-divider-subtle">
              <TabsTab value="permissions">
                {t(($) => $['permissionSet.permissions'], { ns: 'permission' })}
              </TabsTab>
              <TabsTab value="members">
                {t(($) => $['role.columns.members'], { ns: 'permission' })}
                {members && <span className="ms-1 tabular-nums">{members.length}</span>}
              </TabsTab>
              <TabsIndicator />
            </TabsList>
            <TabsPanel value="permissions">
              <SettingsBoundary fallback={<LoadingPlaceholder className="py-10" />}>
                <PermissionEditor
                  roleId={role.id}
                  keys={keys}
                  onKeysChange={isReadOnly ? undefined : setKeys}
                />
              </SettingsBoundary>
            </TabsPanel>
            <TabsPanel value="members">
              <SettingsBoundary fallback={<LoadingPlaceholder className="py-10" />}>
                <RoleMembers role={role} />
              </SettingsBoundary>
            </TabsPanel>
          </Tabs>
        ) : (
          <SettingsBoundary fallback={<LoadingPlaceholder className="py-10" />}>
            <NewRolePermissions keys={keys} onKeysChange={setKeys} />
          </SettingsBoundary>
        )}
      </SheetBody>
      {!isReadOnly && (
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
      )}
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
  const language = getAccessControlTemplateLanguage(useLocale())
  const client = useQueryClient()
  const { data } = useSuspenseQuery(roleListOptions(language))
  const roles = (data.data ?? []).filter((role) => role.role_tag !== 'owner')

  return (
    <>
      <StartFromSelect
        options={roles}
        onSelect={(role) => {
          const defaultKeys = RESOURCE_TYPES.flatMap((resourceType) => {
            const sets = client.getQueryData(
              permissionSetListOptions(resourceType, language).queryKey,
            )
            return role ? [...getDefaultSetPermissions(role.id, sets?.items ?? []).keys()] : []
          })
          onKeysChange(new Set([...(role?.permission_keys ?? []), ...defaultKeys]))
        }}
      />
      <PermissionEditor keys={keys} onKeysChange={onKeysChange} />
    </>
  )
}

function RoleMembers({ role }: { role: RbacRole }) {
  const { t } = useTranslation(['permission'])
  const locale = useLocale()
  const { data } = useSuspenseQuery(memberListOptions(getAccessControlTemplateLanguage(locale)))
  const members = data.accounts.filter((member) => member.roles?.some(({ id }) => id === role.id))

  return (
    <>
      <p className="system-xs-regular text-text-tertiary">{t(($) => $['role.membersHint'])}</p>
      <ul className="mt-2">
        {members.map((member) => {
          const otherRoles = member.roles?.filter(({ id }) => id !== role.id) ?? []
          return (
            <li
              key={member.id}
              className="flex items-center gap-3 border-b border-divider-subtle py-2.5"
            >
              <Avatar aria-hidden="true">
                <AvatarFallback>{getAvatarInitial(member.name)}</AvatarFallback>
                <AvatarImage src={member.avatar_url || undefined} alt="" />
              </Avatar>
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="truncate system-sm-medium text-text-secondary">{member.name}</span>
                <span className="truncate system-xs-regular text-text-tertiary">
                  {member.email}
                </span>
              </span>
              {otherRoles.length > 0 && (
                <span className="max-w-1/2 truncate system-xs-regular text-text-tertiary">
                  {t(($) => $['role.otherRoles'], {
                    roles: new Intl.ListFormat(locale, {
                      style: 'short',
                      type: 'conjunction',
                    }).format(otherRoles.map(({ name }) => name)),
                  })}
                </span>
              )}
            </li>
          )
        })}
      </ul>
    </>
  )
}
