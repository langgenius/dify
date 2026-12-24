import type {
  AccountWithRoleResponse,
  RbacResourceType,
  RbacRole,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { SheetHandle } from '@langgenius/dify-ui/sheet'
import type { RefObject } from 'react'
import type { RoleEditorTarget } from './role-editor'
import { createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { Avatar, AvatarFallback, AvatarGroup, AvatarImage } from '@langgenius/dify-ui/avatar'
import { SheetTrigger } from '@langgenius/dify-ui/sheet'
import { useMutation, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { getAvatarInitial } from '@/utils/avatar'
import { isWorkspacePermissionVisible } from '../workspace-permission-visibility'
import { AccessLevelLabel } from './access-level-label'
import {
  getAccessLevels,
  getDefaultSetPermissions,
  getResourceAccess,
  RESOURCE_TYPES,
} from './access-levels'
import { DeleteRoleDialog } from './delete-role-dialog'
import { DuplicateRoleDialog } from './duplicate-role-dialog'
import { ItemMenu } from './item-menu'
import { getPermissionName } from './permission-text'
import { memberListOptions, permissionSetListOptions, roleListOptions } from './queries'
import { ROLE_TABLE_COLUMNS, RoleTable } from './role-table'

const VISIBLE_AVATARS = 2

export function RoleList({
  editorHandle,
  addRoleRef,
}: {
  editorHandle: SheetHandle<RoleEditorTarget>
  addRoleRef: RefObject<HTMLButtonElement | null>
}) {
  const { t } = useTranslation(['permission'])
  const language = getAccessControlTemplateLanguage(useLocale())
  const { data: roleList } = useSuspenseQuery(roleListOptions(language))
  const { data: members } = useQuery(memberListOptions(language))
  const [duplicateHandle] = useState(() => createAlertDialogHandle<RbacRole>())
  const duplication = useMutation(
    consoleQuery.workspaces.current.rbac.roles.byRoleId.copy.post.mutationOptions(),
  )
  const [deleteHandle] = useState(() => createAlertDialogHandle<RbacRole>())
  const roles = roleList.data ?? []

  return (
    <>
      <RoleTable>
        {(['builtin', 'custom'] as const).map((group) => {
          const groupRoles = roles.filter(
            (role) => (role.is_builtin ?? false) === (group === 'builtin'),
          )
          return (
            groupRoles.length > 0 && (
              <tbody key={group}>
                <tr>
                  <th
                    scope="rowgroup"
                    colSpan={ROLE_TABLE_COLUMNS}
                    className="ps-3 pt-5 pb-1 text-start system-xs-semibold text-text-tertiary"
                  >
                    {t(($) => $[`role.groups.${group}`])}
                  </th>
                </tr>
                {groupRoles.map((role) => {
                  const roleMembers = members?.accounts.filter((member) =>
                    member.roles?.some(({ id }) => id === role.id),
                  )
                  return (
                    <RoleRow
                      key={role.id}
                      role={role}
                      members={roleMembers}
                      editorHandle={editorHandle}
                      onDuplicate={() => {
                        if (roleMembers?.length === 0)
                          duplication.mutate({
                            params: { role_id: role.id },
                            body: { copy_member: false },
                          })
                        else duplicateHandle.openWithPayload(role)
                      }}
                      onDelete={() => deleteHandle.openWithPayload(role)}
                    />
                  )
                })}
              </tbody>
            )
          )
        })}
      </RoleTable>
      <DuplicateRoleDialog handle={duplicateHandle} />
      <DeleteRoleDialog handle={deleteHandle} fallbackFocusRef={addRoleRef} />
    </>
  )
}

function RoleRow({
  role,
  members,
  editorHandle,
  onDuplicate,
  onDelete,
}: {
  role: RbacRole
  members?: AccountWithRoleResponse[]
  editorHandle: SheetHandle<RoleEditorTarget>
  onDuplicate: () => void
  onDelete: () => void
}) {
  const { t } = useTranslation(['permission'])
  const nameId = useId()

  return (
    <tr className="relative border-b border-divider-subtle hover:bg-state-base-hover-subtle">
      <th scope="row" aria-labelledby={nameId} className="py-3 ps-3 pe-4 text-start font-normal">
        <SheetTrigger<RoleEditorTarget>
          handle={editorHandle}
          payload={{ role }}
          aria-labelledby={nameId}
          className="absolute inset-0 rounded-lg -outline-offset-2"
        />
        <span id={nameId} className="block truncate system-sm-semibold text-text-primary">
          {role.name}
        </span>
        <p className="mt-0.5 line-clamp-2 system-xs-regular text-text-tertiary">
          {role.description || t(($) => $['role.noDescription'])}
        </p>
      </th>
      {RESOURCE_TYPES.map((resourceType) => (
        <td key={resourceType} className="pe-2 system-xs-regular text-text-secondary">
          <RoleResourceAccess role={role} resourceType={resourceType} />
        </td>
      ))}
      <td className="pe-2 system-xs-regular text-text-secondary">
        <ManagedAreas keys={role.permission_keys ?? []} />
      </td>
      <td className="system-xs-regular text-text-secondary tabular-nums">
        {members && members.length > 0 && (
          <span className="flex items-center gap-1.5">
            <AvatarGroup size="sm" aria-hidden="true">
              {members.slice(0, VISIBLE_AVATARS).map((member) => (
                <Avatar key={member.id}>
                  <AvatarFallback>{getAvatarInitial(member.name)}</AvatarFallback>
                  <AvatarImage src={member.avatar_url || undefined} alt="" />
                </Avatar>
              ))}
            </AvatarGroup>
            <span className="sr-only">
              {t(($) => $['role.memberCount'], { count: members.length })}
            </span>
            <span aria-hidden>{members.length}</span>
          </span>
        )}
        {members?.length === 0 && (
          <span className="text-text-tertiary">
            <span className="sr-only">{t(($) => $['role.memberCount'], { count: 0 })}</span>
            <span aria-hidden>0</span>
          </span>
        )}
      </td>
      <td className="relative pe-3 text-end">
        <ItemMenu
          name={role.name}
          isBuiltin={role.is_builtin ?? false}
          onOpen={() => editorHandle.openWithPayload({ role })}
          onDuplicate={onDuplicate}
          onDelete={onDelete}
        />
      </td>
    </tr>
  )
}

/** The access a role really gives: its own permissions and its default permission sets. */
function RoleResourceAccess({
  role,
  resourceType,
}: {
  role: RbacRole
  resourceType: RbacResourceType
}) {
  const language = getAccessControlTemplateLanguage(useLocale())
  const { data } = useSuspenseQuery(permissionSetListOptions(resourceType, language))
  const matrix = data.items ?? []
  const access = getResourceAccess(
    getAccessLevels(resourceType, matrix),
    new Set([...(role.permission_keys ?? []), ...getDefaultSetPermissions(role.id, matrix).keys()]),
  )

  return <AccessLevelLabel access={access} resourceType={resourceType} className="flex" />
}

/** Names what a role can manage beyond its resources, starting with what needs the most care. */
function ManagedAreas({ keys }: { keys: readonly string[] }) {
  const { t } = useTranslation(['permission', 'permissionDescriptions', 'permissionKeys'])
  const { t: tNavigation } = useTranslation(['navigation'])
  const locale = useLocale()
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const { data: catalog } = useSuspenseQuery(
    consoleQuery.workspaces.current.rbac.rolePermissions.catalog.get.queryOptions({ input: {} }),
  )
  const sensitiveAreas = [
    { name: tNavigation(($) => $['settings.members']), keys: ['workspace.member.manage'] },
    { name: t(($) => $['role.tab']), keys: ['workspace.role.manage'] },
    {
      name: tNavigation(($) => $['settings.billing']),
      keys: ['billing.manage', 'billing.subscription.manage'],
    },
  ]
  const sensitiveNames = sensitiveAreas.flatMap((area) =>
    area.keys.some((key) => keys.includes(key)) ? [area.name] : [],
  )
  const otherNames = (catalog.groups ?? [])
    .filter(({ group_key }) => !RESOURCE_TYPES.some((resourceType) => resourceType === group_key))
    .flatMap((group) => group.permissions ?? [])
    .filter(
      ({ key }) =>
        key.endsWith('.manage') &&
        keys.includes(key) &&
        isWorkspacePermissionVisible(key, deploymentEdition) &&
        !sensitiveAreas.some((area) => area.keys.includes(key)),
    )
    .map(({ key, name }) => getPermissionName(t, key, name))
  const names = [...sensitiveNames, ...otherNames]
  if (names.length === 0)
    return (
      <span className="text-text-tertiary">
        <span className="sr-only">{t(($) => $['level.none'])}</span>
        <span aria-hidden>—</span>
      </span>
    )

  const visibleNames = names.slice(0, sensitiveNames.length || 1)
  const hiddenCount = names.length - visibleNames.length

  return (
    <>
      {new Intl.ListFormat(locale, { style: 'short', type: 'conjunction' }).format(visibleNames)}
      {hiddenCount > 0 && <span className="text-text-tertiary tabular-nums"> +{hiddenCount}</span>}
    </>
  )
}
