import type {
  AccessPolicy,
  RbacResourceType,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { EditorRefs } from './editor-sheet'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { consoleQuery } from '@/service/console'
import {
  filterVisibleCatalogGroups,
  useOptionalWorkspacePermissionVisibility,
} from '../workspace-permission-visibility'
import { EditorForm } from './editor-form'
import { SetPermissions } from './permission-set-permissions'
import { permissionSetCatalogOptions } from './queries'
import { SettingsBoundary } from './settings-boundary'

/** The permission set to edit, or none to create one for the resource type. */
export type PermissionSetEditorTarget = {
  resourceType: RbacResourceType
  policy?: AccessPolicy
}

export function PermissionSetEditor({
  resourceType,
  policy,
  onSaved,
  ...refs
}: PermissionSetEditorTarget & EditorRefs & { onSaved: (id: string) => void }) {
  const { t } = useTranslation(['permission'])
  const accessPolicies = consoleQuery.workspaces.current.rbac.accessPolicies
  const createSet = useMutation(
    accessPolicies.post.mutationOptions({ meta: { errorToast: false } }),
  )
  const updateSet = useMutation(
    accessPolicies.byPolicyId.put.mutationOptions({ meta: { errorToast: false } }),
  )

  const { data: catalog } = useQuery(permissionSetCatalogOptions(resourceType))
  const visibility = useOptionalWorkspacePermissionVisibility()
  const visibleGroups = visibility
    ? filterVisibleCatalogGroups(catalog?.groups, visibility)
    : undefined

  return (
    <EditorForm
      {...refs}
      saved={policy}
      title={policy ? policy.name : t(($) => $[`permissionSet.modal.create.${resourceType}.title`])}
      description={t(($) => $[`permissionSet.scope.${resourceType}`])}
      nameLabel={t(($) => $['permissionSet.nameLabel'])}
      namePlaceholder={t(($) => $['permissionSet.namePlaceholder'])}
      descriptionPlaceholder={t(($) => $['permissionSet.descriptionPlaceholder'])}
      impact={t(($) => $['changes.affectedResources'])}
      requirementScope={{ groups: visibleGroups }}
      error={createSet.error ?? updateSet.error}
      isSaving={createSet.isPending || updateSet.isPending}
      onSave={(body) => {
        if (policy)
          updateSet.mutate(
            { params: { policy_id: policy.id }, body },
            { onSuccess: ({ id }) => onSaved(id) },
          )
        else
          createSet.mutate(
            { body: { ...body, resource_type: resourceType } },
            { onSuccess: ({ id }) => onSaved(id) },
          )
      }}
    >
      {(keys, onKeysChange, onFill) => (
        <SettingsBoundary fallback={<LoadingPlaceholder className="py-10" />}>
          <SetPermissions
            resourceType={resourceType}
            keys={keys}
            onKeysChange={onKeysChange}
            onFill={policy ? undefined : onFill}
          />
        </SettingsBoundary>
      )}
    </EditorForm>
  )
}
