import type { RbacResourceType, RbacRole } from '@dify/contracts/api/console/workspaces/types.gen'
import type { SheetHandle } from '@langgenius/dify-ui/sheet'
import type { RefObject } from 'react'
import type { RoleEditorTarget } from './role-editor'
import { createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { SheetTrigger } from '@langgenius/dify-ui/sheet'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { isWorkspacePermissionVisible } from '../workspace-permission-visibility'
import { AccessLevelLabel } from './access-level-label'
import {
  getAccessLevels,
  getDefaultSetPermissions,
  getResourceAccess,
  RESOURCE_TYPES,
} from './access-levels'
import { DeleteRoleDialog } from './delete-role-dialog'
import { ItemMenu } from './item-menu'
import { getPermissionName } from './permission-text'
import { memberListOptions, permissionSetListOptions, roleListOptions } from './queries'
import { ROLE_TABLE_COLUMNS, RoleTable } from './role-table'

export function RoleList({
  editorHandle,
  viewerHandle,
  addRoleRef,
  onDuplicate,
}: {
  editorHandle: SheetHandle<RoleEditorTarget>
  viewerHandle: SheetHandle<RbacRole>
  addRoleRef: RefObject<HTMLButtonElement | null>
  onDuplicate: (role: RbacRole) => void
}) {
  const { t } = useTranslation(['permission'])
  const language = getAccessControlTemplateLanguage(useLocale())
  const { data: roleList } = useSuspenseQuery(roleListOptions(language))
  const { data: members } = useQuery(memberListOptions(language))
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
                {groupRoles.map((role) => (
                  <RoleRow
                    key={role.id}
                    role={role}
                    memberCount={
                      members?.accounts.filter((member) =>
                        member.roles?.some(({ id }) => id === role.id),
                      ).length
                    }
                    editorHandle={editorHandle}
                    viewerHandle={viewerHandle}
                    onDuplicate={() => onDuplicate(role)}
                    onDelete={() => deleteHandle.openWithPayload(role)}
                  />
                ))}
              </tbody>
            )
          )
        })}
      </RoleTable>
      <DeleteRoleDialog handle={deleteHandle} fallbackFocusRef={addRoleRef} />
    </>
  )
}

function RoleRow({
  role,
  memberCount,
  editorHandle,
  viewerHandle,
  onDuplicate,
  onDelete,
}: {
  role: RbacRole
  /** Unknown until the members have loaded. */
  memberCount?: number
  editorHandle: SheetHandle<RoleEditorTarget>
  viewerHandle: SheetHandle<RbacRole>
  onDuplicate: () => void
  onDelete: () => void
}) {
  const { t } = useTranslation(['permission'])
  const nameId = useId()

  return (
    <tr className="relative border-b border-divider-subtle hover:bg-state-base-hover-subtle has-data-popup-open:bg-state-base-hover-subtle">
      <th scope="row" aria-labelledby={nameId} className="py-3 ps-3 pe-4 text-start font-normal">
        {role.is_builtin ? (
          <SheetTrigger<RbacRole>
            handle={viewerHandle}
            payload={role}
            aria-labelledby={nameId}
            className="absolute inset-0 rounded-lg -outline-offset-2"
          />
        ) : (
          <SheetTrigger<RoleEditorTarget>
            handle={editorHandle}
            payload={{ role }}
            aria-labelledby={nameId}
            className="absolute inset-0 rounded-lg -outline-offset-2"
          />
        )}
        <span
          id={nameId}
          aria-hidden
          className="block truncate system-sm-semibold text-text-primary"
        >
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
      <td
        className={cn(
          'system-xs-regular tabular-nums',
          memberCount ? 'text-text-secondary' : 'text-text-tertiary',
        )}
      >
        {memberCount}
      </td>
      <td className="pe-3 text-end">
        <span className="relative">
          <ItemMenu
            name={role.name}
            isBuiltin={role.is_builtin ?? false}
            onOpen={() => {
              if (role.is_builtin) viewerHandle.openWithPayload(role)
              else editorHandle.openWithPayload({ role })
            }}
            onDuplicate={onDuplicate}
            onDelete={onDelete}
          />
        </span>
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
  const { data: catalog } = useSuspenseQuery(
    consoleQuery.workspaces.current.rbac.rolePermissions.catalog.get.queryOptions({ input: {} }),
  )
  const matrix = data.items ?? []
  const access = getResourceAccess(
    getAccessLevels(resourceType, matrix),
    new Set([...(role.permission_keys ?? []), ...getDefaultSetPermissions(role.id, matrix).keys()]),
  )
  // Permissions such as creating apps belong to no level, but a role with only those has access.
  if (!access.level)
    access.extraKeys = (
      catalog.groups?.find(({ group_key }) => group_key === resourceType)?.permissions ?? []
    ).flatMap(({ key }) =>
      role.permission_keys?.includes(key) || access.extraKeys.includes(key) ? [key] : [],
    )

  return <AccessLevelLabel access={access} resourceType={resourceType} className="flex" />
}

/** Names what a role can manage beyond its resources, starting with what needs the most care. */
function ManagedAreas({ keys }: { keys: readonly string[] }) {
  const { t } = useTranslation(['permission', 'permissionDescriptions', 'permissionKeys'])
  const { t: tNavigation } = useTranslation(['navigation'])
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const { data: catalog } = useSuspenseQuery(
    consoleQuery.workspaces.current.rbac.rolePermissions.catalog.get.queryOptions({ input: {} }),
  )
  const held = (catalog.groups ?? [])
    .filter(({ group_key }) => !RESOURCE_TYPES.some((resourceType) => resourceType === group_key))
    .flatMap((group) => group.permissions ?? [])
    .filter(
      ({ key }) =>
        key.endsWith('.manage') &&
        keys.includes(key) &&
        isWorkspacePermissionVisible(key, deploymentEdition),
    )
  const sensitiveAreas = [
    { name: tNavigation(($) => $['settings.members']), keys: ['workspace.member.manage'] },
    { name: t(($) => $['role.tab']), keys: ['workspace.role.manage'] },
    {
      name: tNavigation(($) => $['settings.billing']),
      keys: ['billing.manage', 'billing.subscription.manage'],
    },
  ].filter((area) => held.some(({ key }) => area.keys.includes(key)))
  const others = held.filter(({ key }) => !sensitiveAreas.some((area) => area.keys.includes(key)))
  const [firstOther] = others
  if (sensitiveAreas.length === 0 && !firstOther)
    return (
      <span className="text-text-tertiary">
        <span className="sr-only">{t(($) => $['role.managesNothing'])}</span>
        <span aria-hidden>—</span>
      </span>
    )

  const names: string[] = sensitiveAreas.map(({ name }) => name)
  if (names.length === 0 && firstOther)
    names.push(getPermissionName(t, firstOther.key, firstOther.name))
  const hiddenCount = sensitiveAreas.length > 0 ? others.length : others.length - 1

  return (
    <span className="flex flex-wrap gap-1">
      {names.map((name) => (
        <Badge key={name} className="max-w-full">
          <span className="truncate">{name}</span>
        </Badge>
      ))}
      {hiddenCount > 0 && <Badge>+{hiddenCount}</Badge>}
    </span>
  )
}
