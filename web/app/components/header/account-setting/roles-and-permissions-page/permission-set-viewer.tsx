import type {
  AccessPolicy,
  RbacResourceType,
} from '@dify/contracts/api/console/workspaces/types.gen'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { SetPermissions } from './permission-set-permissions'
import { permissionSetDuplicationFilter } from './queries'
import { SettingsBoundary } from './settings-boundary'
import { ViewerContent } from './viewer-sheet'

export type PermissionSetViewerTarget = { resourceType: RbacResourceType; policy: AccessPolicy }

export function PermissionSetViewer({
  resourceType,
  policy,
  requiresUpgrade = false,
  duplicateDisabled = false,
  onDuplicate,
}: PermissionSetViewerTarget & {
  requiresUpgrade?: boolean
  duplicateDisabled?: boolean
  onDuplicate: () => void
}) {
  const { t } = useTranslation(['permission'])

  return (
    <ViewerContent
      title={policy.name}
      description={policy.description}
      hint={
        requiresUpgrade
          ? t(($) => $['role.upgradeTip.description'])
          : policy.is_builtin
            ? t(($) => $['permissionSet.builtinHint'])
            : undefined
      }
      duplicationFilter={permissionSetDuplicationFilter(policy.id)}
      duplicateDisabled={duplicateDisabled}
      onDuplicate={onDuplicate}
    >
      <SettingsBoundary key={resourceType} fallback={<LoadingPlaceholder className="py-10" />}>
        <SetPermissions resourceType={resourceType} keys={new Set(policy.permission_keys)} />
      </SettingsBoundary>
    </ViewerContent>
  )
}
