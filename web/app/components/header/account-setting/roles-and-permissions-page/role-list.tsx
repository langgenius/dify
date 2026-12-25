import type { RbacResourceType, RbacRole } from '@dify/contracts/api/console/workspaces/types.gen'
import type { SheetHandle } from '@langgenius/dify-ui/sheet'
import type { RoleEditorTarget } from './role-editor'
import { cn } from '@langgenius/dify-ui/cn'
import { SheetTrigger } from '@langgenius/dify-ui/sheet'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import {
  isWorkspacePermissionVisible,
  useWorkspacePermissionVisibility,
} from '../workspace-permission-visibility'
import { AccessLevelLabel } from './access-level-label'
import {
  getAccessLevels,
  getDefaultSetPermissions,
  getResourceAccess,
  RESOURCE_TYPES,
} from './access-levels'
import { ItemMenu } from './item-menu'
import { getPermissionName } from './permission-text'
import {
  getRoleMembers,
  memberListOptions,
  permissionSetListOptions,
  roleCatalogOptions,
  roleListOptions,
} from './queries'
import { ROLE_TABLE_COLUMNS, RoleTable } from './role-table'
import { scrollIntoView } from './scroll-into-view'

export function RoleList({
  editorHandle,
  viewerHandle,
  savedId,
  readOnly = false,
  onDuplicate,
  onDelete,
}: {
  editorHandle: SheetHandle<RoleEditorTarget>
  viewerHandle: SheetHandle<RbacRole>
  savedId?: string
  readOnly?: boolean
  onDuplicate: (role: RbacRole) => void
  onDelete: (role: RbacRole) => void
}) {
  const { t } = useTranslation(['permission'])
  const language = getAccessControlTemplateLanguage(useLocale())
  const { data: roleList } = useSuspenseQuery(roleListOptions(language))
  const { data: members } = useQuery(memberListOptions(language))
  const roles = roleList.data ?? []

  return (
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
                  memberCount={members && getRoleMembers(members, role.id).length}
                  isLastSaved={role.id === savedId}
                  readOnly={readOnly}
                  editorHandle={editorHandle}
                  viewerHandle={viewerHandle}
                  onDuplicate={() => onDuplicate(role)}
                  onDelete={() => onDelete(role)}
                />
              ))}
            </tbody>
          )
        )
      })}
    </RoleTable>
  )
}

function RoleRow({
  role,
  memberCount,
  isLastSaved,
  readOnly,
  editorHandle,
  viewerHandle,
  onDuplicate,
  onDelete,
}: {
  role: RbacRole
  /** Unknown until the members have loaded. */
  memberCount?: number
  isLastSaved: boolean
  readOnly: boolean
  editorHandle: SheetHandle<RoleEditorTarget>
  viewerHandle: SheetHandle<RbacRole>
  onDuplicate: () => void
  onDelete: () => void
}) {
  const { t } = useTranslation(['navigation', 'permission'])
  const locale = useLocale()
  const nameId = useId()
  const openAsViewer = (role.is_builtin ?? false) || readOnly
  // Who can hand out access matters most, so it is not left to the sheet.
  const managedAreas = [
    { key: 'workspace.member.manage', name: t(($) => $['settings.members'], { ns: 'navigation' }) },
    { key: 'workspace.role.manage', name: t(($) => $['role.tab'], { ns: 'permission' }) },
  ].flatMap(({ key, name }) => (role.permission_keys?.includes(key) ? [name] : []))

  return (
    <tr
      ref={isLastSaved ? scrollIntoView : undefined}
      className="relative border-b border-divider-subtle hover:bg-state-base-hover-subtle has-data-popup-open:bg-state-base-hover-subtle"
    >
      <th scope="row" aria-labelledby={nameId} className="py-3 ps-3 pe-4 text-start font-normal">
        {openAsViewer ? (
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
        {managedAreas.length > 0 && (
          <p className="mt-0.5 system-xs-medium text-text-secondary">
            {t(($) => $['role.manages'], {
              ns: 'permission',
              areas: new Intl.ListFormat(locale, { type: 'conjunction' }).format(managedAreas),
            })}
          </p>
        )}
        <p className="mt-0.5 system-xs-regular wrap-break-word text-text-tertiary">
          {role.is_builtin &&
            role.role_tag === 'owner' &&
            `${t(($) => $['role.ownerOnly'], { ns: 'permission' })} `}
          {role.description || t(($) => $['role.noDescription'], { ns: 'permission' })}
        </p>
      </th>
      {RESOURCE_TYPES.map((resourceType) => (
        <td key={resourceType} className="pe-3 system-xs-regular text-text-secondary">
          <RoleResourceAccess role={role} resourceType={resourceType} />
        </td>
      ))}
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
            readOnly={readOnly}
            onOpen={() => {
              if (openAsViewer) viewerHandle.openWithPayload(role)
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
  const { t } = useTranslation(['permission', 'permissionDescriptions', 'permissionKeys'])
  const language = getAccessControlTemplateLanguage(useLocale())
  const { data } = useSuspenseQuery(permissionSetListOptions(resourceType, language))
  const { data: catalog } = useSuspenseQuery(roleCatalogOptions())
  const visibility = useWorkspacePermissionVisibility()
  const isVisible = (key: string) => isWorkspacePermissionVisible(key, visibility)
  const matrix = data.items ?? []
  const heldKeys = new Set([
    ...(role.permission_keys ?? []),
    ...getDefaultSetPermissions(role.id, matrix).keys(),
  ])
  const areaKeys =
    catalog.groups
      ?.find(({ group_key }) => group_key === resourceType)
      ?.permissions?.map(({ key }) => key)
      .filter(isVisible) ?? []

  const access = getResourceAccess(
    getAccessLevels(resourceType, matrix, isVisible),
    areaKeys,
    heldKeys,
  )
  const { level, extraKeys } = access
  // Deleting is what cannot be undone, so it is named before anything else.
  const namedKey = extraKeys.find((key) => key === `${resourceType}.acl.delete`) ?? extraKeys[0]
  const permission = namedKey && getPermissionName(t, namedKey)

  return (
    <>
      <span className="flex items-center gap-1">
        <AccessLevelLabel access={access} resourceType={resourceType} />
        {!level && extraKeys.length > 0 && (
          <span className="shrink-0 text-text-tertiary tabular-nums">
            {extraKeys.length}/{areaKeys.length}
          </span>
        )}
      </span>
      {level && permission && (
        <span className="mt-0.5 block text-text-tertiary">
          {extraKeys.length === 1
            ? t(($) => $['level.extra'], { permission })
            : t(($) => $['level.extras'], { permission, total: extraKeys.length })}
        </span>
      )}
    </>
  )
}
