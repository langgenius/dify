import type {
  AccessMatrixItem,
  AccessPolicy,
  RbacResourceType,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { SheetHandle } from '@langgenius/dify-ui/sheet'
import type { RefObject } from 'react'
import type { PermissionSetEditorTarget } from './permission-set-editor'
import type { PermissionSetViewerTarget } from './permission-set-viewer'
import { createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { Badge } from '@langgenius/dify-ui/badge'
import { SheetTrigger } from '@langgenius/dify-ui/sheet'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { DeleteDialog } from './delete-dialog'
import { ItemMenu } from './item-menu'
import { roleListOptions } from './queries'

export function PermissionSetList({
  matrix,
  resourceType,
  editorHandle,
  viewerHandle,
  addSetRef,
  onDuplicate,
}: {
  matrix: AccessMatrixItem[]
  resourceType: RbacResourceType
  editorHandle: SheetHandle<PermissionSetEditorTarget>
  viewerHandle: SheetHandle<PermissionSetViewerTarget>
  addSetRef: RefObject<HTMLButtonElement | null>
  onDuplicate: (policy: AccessPolicy) => void
}) {
  const { t } = useTranslation(['permission'])
  const language = getAccessControlTemplateLanguage(useLocale())
  // A binding can name a role that the workspace does not list.
  const { data: roleList } = useQuery(roleListOptions(language))
  const [deleteHandle] = useState(() => createAlertDialogHandle<AccessPolicy>())
  const accessPolicies = consoleQuery.workspaces.current.rbac.accessPolicies.byPolicyId
  const deletion = useMutation(
    accessPolicies.delete.mutationOptions({ meta: { errorToast: false } }),
  )

  return (
    <>
      <ul>
        {matrix.map(
          ({ policy, roles }) =>
            policy && (
              <PermissionSetRow
                key={policy.id}
                policy={policy}
                roles={roles?.filter(
                  ({ role_id }) => !roleList || roleList.data?.some(({ id }) => id === role_id),
                )}
                resourceType={resourceType}
                editorHandle={editorHandle}
                viewerHandle={viewerHandle}
                onDuplicate={() => onDuplicate(policy)}
                onDelete={() => deleteHandle.openWithPayload(policy)}
              />
            ),
        )}
      </ul>
      <DeleteDialog
        handle={deleteHandle}
        deletion={deletion}
        description={t(($) => $['permissionSet.deleteDescription'])}
        fallbackFocusRef={addSetRef}
        onDelete={(policy, options) =>
          deletion.mutate({ params: { policy_id: policy.id } }, options)
        }
      />
    </>
  )
}

function PermissionSetRow({
  policy,
  roles,
  resourceType,
  editorHandle,
  viewerHandle,
  onDuplicate,
  onDelete,
}: Pick<AccessMatrixItem, 'roles'> & {
  policy: AccessPolicy
  resourceType: RbacResourceType
  editorHandle: SheetHandle<PermissionSetEditorTarget>
  viewerHandle: SheetHandle<PermissionSetViewerTarget>
  onDuplicate: () => void
  onDelete: () => void
}) {
  const { t } = useTranslation(['permission'])
  const locale = useLocale()
  const nameId = useId()
  const target = { resourceType, policy }

  return (
    <li className="relative flex items-center gap-4 border-b border-divider-subtle px-3 py-3 hover:bg-state-base-hover-subtle has-data-popup-open:bg-state-base-hover-subtle">
      {policy.is_builtin ? (
        <SheetTrigger<PermissionSetViewerTarget>
          handle={viewerHandle}
          payload={target}
          aria-labelledby={nameId}
          className="absolute inset-0 rounded-lg -outline-offset-2"
        />
      ) : (
        <SheetTrigger<PermissionSetEditorTarget>
          handle={editorHandle}
          payload={target}
          aria-labelledby={nameId}
          className="absolute inset-0 rounded-lg -outline-offset-2"
        />
      )}
      <div className="min-w-0 flex-1">
        <span className="flex items-center gap-1.5">
          <span id={nameId} aria-hidden className="truncate system-sm-semibold text-text-primary">
            {policy.name}
          </span>
          {!policy.is_builtin && (
            <Badge size="xs" className="shrink-0">
              {t(($) => $['level.custom'])}
            </Badge>
          )}
        </span>
        <p className="mt-0.5 truncate system-xs-regular text-text-tertiary">
          {policy.description || t(($) => $['role.noDescription'])}
        </p>
      </div>
      {roles && roles.length > 0 && (
        <span className="hidden w-52 shrink-0 system-xs-regular text-text-tertiary sm:block">
          {t(($) => $['permissionSet.defaultFor'], {
            roles: new Intl.ListFormat(locale, { style: 'short', type: 'conjunction' }).format(
              roles.map((role) => role.role_name),
            ),
          })}
        </span>
      )}
      <span className="relative shrink-0">
        <ItemMenu
          name={policy.name}
          isBuiltin={policy.is_builtin ?? false}
          onOpen={() => (policy.is_builtin ? viewerHandle : editorHandle).openWithPayload(target)}
          onDuplicate={onDuplicate}
          onDelete={onDelete}
        />
      </span>
    </li>
  )
}

export function PermissionSetListSkeleton() {
  return (
    <ul aria-busy="true">
      {Array.from({ length: 4 }, (_, index) => (
        <li key={index} className="flex items-center gap-4 border-b border-divider-subtle p-3">
          <span className="flex-1">
            <SkeletonText className="w-28 system-sm-semibold" />
            <SkeletonText className="mt-0.5 w-64 system-xs-regular" />
          </span>
          <span className="size-8" />
        </li>
      ))}
    </ul>
  )
}
