import { cn } from '@langgenius/dify-ui/cn'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { WorkspaceAvatar } from '@/app/components/base/workspace-avatar'
import { currentWorkspaceAtom, isCurrentWorkspaceOwnerAtom } from '@/context/workspace-state'
import { InviteButton } from './invite-button'
import { MembersHeaderCard } from './members-header-card'
import { MembersTable } from './members-table'

export function MembersPageSkeleton({ canManageMembers }: { canManageMembers: boolean }) {
  const { t } = useTranslation(['navigation'])
  const currentWorkspace = useAtomValue(currentWorkspaceAtom)
  const isCurrentWorkspaceOwner = useAtomValue(isCurrentWorkspaceOwnerAtom)

  return (
    <div className="flex flex-col">
      <MembersHeaderCard>
        <div className="flex min-w-0 grow basis-48 items-center gap-3">
          <WorkspaceAvatar name={currentWorkspace.name} size="2xl" className="shrink-0" />
          <div className="min-w-0 grow">
            <div
              className={cn(
                'flex items-center system-md-semibold text-text-secondary',
                isCurrentWorkspaceOwner && 'min-h-6',
              )}
            >
              <span className="min-w-0 wrap-anywhere">{currentWorkspace.name}</span>
            </div>
            <SkeletonText className="mt-1 w-20 system-xs-medium" />
          </div>
        </div>
        {canManageMembers && <InviteButton disabled />}
      </MembersHeaderCard>
      <div
        role="region"
        aria-label={t(($) => $['settings.members'], { ns: 'navigation' })}
        aria-busy="true"
        className="overflow-x-auto"
      >
        <MembersTable canManage={canManageMembers}>
          <tbody>
            {Array.from({ length: 3 }, (_, index) => (
              <tr key={index} className="border-b border-divider-subtle">
                <td className="px-3 py-2">
                  <div className="flex items-center">
                    <Skeleton className="me-2 size-6 rounded-full" />
                    <div>
                      <SkeletonText className="w-28 system-sm-medium" />
                      <SkeletonText className="w-36 system-xs-regular" />
                    </div>
                  </div>
                </td>
                <td className="py-2">
                  <SkeletonText className="w-16 system-sm-regular" />
                </td>
                <td className="px-3 py-2">
                  <Skeleton className="h-5 w-14 rounded-md" />
                </td>
                <td className="px-3 py-2">
                  <SkeletonText className="w-14 system-xs-regular" />
                </td>
                {canManageMembers && <td className="px-3 py-2" />}
              </tr>
            ))}
          </tbody>
        </MembersTable>
      </div>
    </div>
  )
}
