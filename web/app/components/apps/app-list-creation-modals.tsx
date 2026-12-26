import type { DialogProps } from '@langgenius/dify-ui/dialog'
import type { AppType } from './app-type'
import { lazy, Suspense } from 'react'
import { useDifyBuilderAvailability } from '@/features/dify-builder/use-enabled'

const BlankAppDialog = lazy(() => import('@/features/app-creation/blank-dialog'))
const CreateAppModal = lazy(() => import('@/app/components/app/create-app-modal'))
const CreateFromDSLDialog = lazy(() => import('@/features/app-creation/dsl-dialog'))
const CreateAppTemplateDialog = lazy(() => import('@/features/app-creation/template-dialog'))

export type AppListCreationDialog =
  | { type: 'blank' }
  | { type: 'template' }
  | { type: 'dsl'; droppedFile?: File }
  | null

export function AppListCreationModals({
  canCreateApp,
  defaultMode,
  dialog,
  onOpenChange,
  onOpenBlank,
  onOpenTemplate,
}: {
  canCreateApp: boolean
  defaultMode: AppType
  dialog: AppListCreationDialog
  onOpenChange: DialogProps['onOpenChange']
  onOpenBlank: () => void
  onOpenTemplate: () => void
}) {
  const { enabled: isBuilderEnabled, isPending: isBuilderFeaturePending } =
    useDifyBuilderAvailability()
  if (!canCreateApp) return null

  return (
    <>
      {isBuilderEnabled ? (
        <Suspense fallback={null}>
          <BlankAppDialog
            open={dialog?.type === 'blank'}
            defaultMode={defaultMode}
            onOpenChange={onOpenChange}
            onCreateTemplate={onOpenTemplate}
          />
        </Suspense>
      ) : (
        !isBuilderFeaturePending && (
          <Suspense fallback={null}>
            <CreateAppModal
              open={dialog?.type === 'blank'}
              defaultAppMode={defaultMode}
              onOpenChange={onOpenChange}
              onCreateFromTemplate={onOpenTemplate}
            />
          </Suspense>
        )
      )}
      <Suspense fallback={null}>
        <CreateFromDSLDialog
          open={dialog?.type === 'dsl'}
          listMode="all"
          onOpenChange={onOpenChange}
          droppedFile={dialog?.type === 'dsl' ? dialog.droppedFile : undefined}
        />
      </Suspense>
      <Suspense fallback={null}>
        <CreateAppTemplateDialog
          open={dialog?.type === 'template'}
          onOpenChange={onOpenChange}
          onCreateFromBlank={isBuilderEnabled ? undefined : onOpenBlank}
        />
      </Suspense>
    </>
  )
}
