import type {
  AccessPolicy,
  RbacResourceType,
} from '@dify/contracts/api/console/workspaces/types.gen'
import { Button } from '@langgenius/dify-ui/button'
import {
  SheetBody,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { SetPermissions } from './permission-set-permissions'
import { SettingsBoundary } from './settings-boundary'

export type PermissionSetViewerTarget = { resourceType: RbacResourceType; policy: AccessPolicy }

export function PermissionSetViewer({
  resourceType,
  policy,
  isDuplicating,
  onDuplicate,
}: PermissionSetViewerTarget & { isDuplicating: boolean; onDuplicate: () => void }) {
  const { t } = useTranslation(['common', 'permission'])

  return (
    <>
      <SheetHeader>
        <SheetTitle>{policy.name}</SheetTitle>
        <SheetDescription>{policy.description}</SheetDescription>
        <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </SheetHeader>
      <SheetBody className="flex flex-col gap-4">
        <SettingsBoundary fallback={<LoadingPlaceholder className="py-10" />}>
          <SetPermissions resourceType={resourceType} keys={new Set(policy.permission_keys)} />
        </SettingsBoundary>
      </SheetBody>
      <SheetFooter>
        <p className="me-auto system-xs-regular text-text-tertiary">
          {t(($) => $['permissionSet.builtinHint'], { ns: 'permission' })}
        </p>
        <Button loading={isDuplicating} onClick={onDuplicate}>
          {t(($) => $['common.duplicateAction'], { ns: 'permission' })}
        </Button>
      </SheetFooter>
    </>
  )
}
