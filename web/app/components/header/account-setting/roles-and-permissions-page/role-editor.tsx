import type { RbacRole } from '@dify/contracts/api/console/workspaces/types.gen'
import type { EditorRefs } from './editor-sheet'
import {
  useMutation,
  useQueries,
  useQuery,
  useSuspenseQueries,
  useSuspenseQuery,
} from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import {
  filterVisibleCatalogGroups,
  isWorkspacePermissionVisible,
  useOptionalWorkspacePermissionVisibility,
  useWorkspacePermissionVisibility,
} from '../workspace-permission-visibility'
import { getDefaultSetPermissions, RESOURCE_TYPES } from './access-levels'
import { EditorForm } from './editor-form'
import { FillPermissionsMenu } from './fill-permissions-menu'
import { PermissionEditor } from './permission-editor'
import {
  getRoleMembers,
  memberListOptions,
  permissionSetListOptions,
  roleCatalogOptions,
  roleListOptions,
} from './queries'
import { RoleDetails } from './role-details'
import { SettingsBoundary } from './settings-boundary'

/** The role to edit, or none to create one. */
export type RoleEditorTarget = { role?: RbacRole }

export function RoleEditor({
  role,
  onSaved,
  ...refs
}: RoleEditorTarget & EditorRefs & { onSaved: (id: string) => void }) {
  const { t } = useTranslation(['permission'])
  const roles = consoleQuery.workspaces.current.rbac.roles
  const createRole = useMutation(roles.post.mutationOptions({ meta: { errorToast: false } }))
  const updateRole = useMutation(
    roles.byRoleId.put.mutationOptions({ meta: { errorToast: false } }),
  )
  const language = getAccessControlTemplateLanguage(useLocale())
  const { data: members } = useQuery(memberListOptions(language))
  const { data: catalog } = useQuery(roleCatalogOptions())
  const visibility = useOptionalWorkspacePermissionVisibility()
  const visibleGroups = visibility
    ? filterVisibleCatalogGroups(catalog?.groups, visibility)
    : undefined
  const setLists = useQueries({
    queries: RESOURCE_TYPES.map((resourceType) => permissionSetListOptions(resourceType, language)),
  })
  const defaultKeys = role
    ? setLists.flatMap(({ data }) => [
        ...getDefaultSetPermissions(role.id, data?.items ?? []).keys(),
      ])
    : []

  return (
    <EditorForm
      {...refs}
      saved={role}
      title={role ? role.name : t(($) => $['role.modal.create.title'])}
      description={
        role
          ? t(($) => $['role.modal.edit.description'])
          : t(($) => $['role.modal.create.description'])
      }
      nameLabel={t(($) => $['role.modal.nameLabel'])}
      namePlaceholder={t(($) => $['role.modal.namePlaceholder'])}
      descriptionPlaceholder={t(($) => $['role.modal.descriptionPlaceholder'])}
      impact={
        role &&
        members &&
        t(($) => $['changes.affectedMembers'], { count: getRoleMembers(members, role.id).length })
      }
      requirementScope={{ groups: visibleGroups, defaultKeys, needsPreview: true }}
      error={createRole.error ?? updateRole.error}
      isSaving={createRole.isPending || updateRole.isPending}
      onSave={(body) => {
        if (role)
          updateRole.mutate(
            { params: { role_id: role.id }, body },
            { onSuccess: ({ id }) => onSaved(id) },
          )
        else createRole.mutate({ body }, { onSuccess: ({ id }) => onSaved(id) })
      }}
    >
      {(keys, onKeysChange, onFill) =>
        role ? (
          <RoleDetails role={role} keys={keys} onKeysChange={onKeysChange} />
        ) : (
          <SettingsBoundary fallback={<LoadingPlaceholder className="py-10" />}>
            <NewRolePermissions keys={keys} onKeysChange={onKeysChange} onFill={onFill} />
          </SettingsBoundary>
        )
      }
    </EditorForm>
  )
}

function NewRolePermissions({
  keys,
  onKeysChange,
  onFill,
}: {
  keys: ReadonlySet<string>
  onKeysChange: (keys: ReadonlySet<string>) => void
  onFill: (keys: readonly string[]) => void
}) {
  const { t } = useTranslation(['permission'])
  const language = getAccessControlTemplateLanguage(useLocale())
  const visibility = useWorkspacePermissionVisibility()
  const { data } = useSuspenseQuery(roleListOptions(language))
  const setLists = useSuspenseQueries({
    queries: RESOURCE_TYPES.map((resourceType) => permissionSetListOptions(resourceType, language)),
  })
  const roles = (data.data ?? []).filter((role) => !(role.is_builtin && role.role_tag === 'owner'))

  return (
    <>
      <div className="flex items-center justify-between gap-3">
        <h3 className="system-md-semibold text-text-primary">
          {t(($) => $['permissionSet.permissions'])}
        </h3>
        <FillPermissionsMenu
          label={t(($) => $['startFrom.role'])}
          sources={roles}
          onFill={(role) =>
            onFill(
              [
                ...(role.permission_keys ?? []),
                ...setLists.flatMap(({ data }) => [
                  ...getDefaultSetPermissions(role.id, data.items ?? []).keys(),
                ]),
              ].filter((key) => isWorkspacePermissionVisible(key, visibility)),
            )
          }
        />
      </div>
      <PermissionEditor keys={keys} onKeysChange={onKeysChange} />
    </>
  )
}
