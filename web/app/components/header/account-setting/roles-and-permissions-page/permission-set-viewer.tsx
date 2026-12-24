import type {
  AccessPolicy,
  RbacResourceType,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { ComponentProps } from 'react'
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
  shownIdRef,
  onDuplicate,
}: PermissionSetViewerTarget &
  Pick<ComponentProps<typeof ViewerContent>, 'onDuplicate' | 'shownIdRef'>) {
  const { t } = useTranslation(['permission'])

  return (
    <ViewerContent
      itemId={policy.id}
      shownIdRef={shownIdRef}
      title={policy.name}
      description={policy.description}
      hint={t(($) => $['permissionSet.builtinHint'])}
      duplicationFilter={permissionSetDuplicationFilter(policy.id)}
      onDuplicate={onDuplicate}
    >
      <SettingsBoundary key={resourceType} fallback={<LoadingPlaceholder className="py-10" />}>
        <SetPermissions resourceType={resourceType} keys={new Set(policy.permission_keys)} />
      </SettingsBoundary>
    </ViewerContent>
  )
}
