'use client'

import type { AppType } from './app-type'
import dynamic from 'next/dynamic'
import { useDifyBuilderAvailability } from '@/features/dify-builder/use-enabled'

const BlankAppDialog = dynamic(() => import('@/features/app-creation/blank-dialog'), {
  ssr: false,
})
const CreateAppModal = dynamic(() => import('@/app/components/app/create-app-modal'), {
  ssr: false,
})
const CreateFromDSLDialog = dynamic(() => import('@/features/app-creation/dsl-dialog'), {
  ssr: false,
})
const CreateAppTemplateDialog = dynamic(() => import('@/features/app-creation/template-dialog'), {
  ssr: false,
})

export type AppListCreationDialog =
  | { type: 'blank' }
  | { type: 'template' }
  | { type: 'dsl'; droppedFile?: File }
  | null

export function AppListCreationModals({
  canCreateApp,
  defaultMode,
  dialog,
  onClose,
  onOpenBlank,
  onOpenTemplate,
}: {
  canCreateApp: boolean
  defaultMode: AppType
  dialog: AppListCreationDialog
  onClose: () => void
  onOpenBlank: () => void
  onOpenTemplate: () => void
}) {
  const { enabled: isBuilderEnabled, isPending: isBuilderFeaturePending } =
    useDifyBuilderAvailability()
  if (!canCreateApp) return null

  return (
    <>
      {isBuilderEnabled ? (
        <BlankAppDialog
          open={dialog?.type === 'blank'}
          defaultMode={defaultMode}
          onClose={onClose}
          onCreateTemplate={onOpenTemplate}
        />
      ) : (
        !isBuilderFeaturePending && (
          <CreateAppModal
            open={dialog?.type === 'blank'}
            defaultAppMode={defaultMode}
            onClose={onClose}
            onCreateFromTemplate={onOpenTemplate}
          />
        )
      )}
      <CreateFromDSLDialog
        open={dialog?.type === 'dsl'}
        destination="studio"
        onClose={onClose}
        droppedFile={dialog?.type === 'dsl' ? dialog.droppedFile : undefined}
      />
      <CreateAppTemplateDialog
        open={dialog?.type === 'template'}
        onClose={onClose}
        onCreateFromBlank={isBuilderEnabled ? undefined : onOpenBlank}
      />
    </>
  )
}
