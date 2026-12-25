import type { RbacResourceType } from '@dify/contracts/api/console/workspaces/types.gen'
import { useSuspenseQueries } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import {
  isWorkspacePermissionVisible,
  useWorkspacePermissionVisibility,
} from '../workspace-permission-visibility'
import { getAccessLevels } from './access-levels'
import { FillPermissionsMenu } from './fill-permissions-menu'
import { PermissionChecklist } from './permission-checklist'
import { permissionSetCatalogOptions, permissionSetListOptions } from './queries'

/** Edits or shows the permissions of a permission set. */
export function SetPermissions({
  resourceType,
  keys,
  onKeysChange,
  onFill,
}: {
  resourceType: RbacResourceType
  keys: ReadonlySet<string>
  onKeysChange?: (keys: ReadonlySet<string>) => void
  /** Offers to start from another set, for a new one. */
  onFill?: (keys: readonly string[]) => void
}) {
  const { t } = useTranslation(['permission'])
  const language = getAccessControlTemplateLanguage(useLocale())
  const [{ data }, { data: catalog }] = useSuspenseQueries({
    queries: [
      permissionSetListOptions(resourceType, language),
      permissionSetCatalogOptions(resourceType),
    ],
  })
  const visibility = useWorkspacePermissionVisibility()
  const isVisible = (key: string) => isWorkspacePermissionVisible(key, visibility)
  const permissions = (catalog.groups?.flatMap((group) => group.permissions ?? []) ?? []).filter(
    ({ key }) => isVisible(key),
  )
  const matrix = data.items ?? []

  return (
    <>
      <div className="flex items-center justify-between gap-3">
        <h3 className="system-md-semibold text-text-primary">
          {t(($) => $['permissionSet.permissions'])}
        </h3>
        {onFill && (
          <FillPermissionsMenu
            label={t(($) => $['startFrom.permissionSet'])}
            sources={matrix.flatMap(({ policy }) => (policy ? [policy] : []))}
            onFill={(policy) => onFill((policy.permission_keys ?? []).filter(isVisible))}
          />
        )}
      </div>
      <PermissionChecklist
        permissions={permissions}
        resource={{ type: resourceType, levels: getAccessLevels(resourceType, matrix, isVisible) }}
        keys={keys}
        onKeysChange={onKeysChange}
        className="rounded-xl border border-divider-regular px-2 py-3"
      />
    </>
  )
}
