'use client'

import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useTranslation } from 'react-i18next'
import { BuilderModelSelectorSkeleton } from './builder/panel'
import { SkillBuilderPanelFrame } from './builder/panel-frame'

export function SkillEditorSkeleton({ canEdit }: { canEdit: boolean }) {
  const { t } = useTranslation(['common'])

  return (
    <div
      role="status"
      aria-label={t(($) => $.loading)}
      className="my-1 me-1 flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-lg bg-background-default inset-ring-[0.5px] inset-ring-divider-subtle"
    >
      <div className="flex h-11 shrink-0 items-stretch border-b-[0.5px] border-divider-subtle bg-components-panel-bg-alt">
        <div className="flex w-26.5 shrink-0 items-center gap-1 border-e-[0.5px] border-divider-subtle bg-components-panel-bg px-2.5">
          <span className="flex size-5 shrink-0 items-center justify-center">
            <Skeleton className="size-4" />
          </span>
          <SkeletonText className="w-14 system-sm-medium" />
        </div>
      </div>
      <div className="mt-px min-h-0 flex-1 overflow-hidden px-12 py-8">
        <div className="mx-auto max-w-3xl">
          <div className="mb-3 flex flex-col gap-3 p-2">
            <div className="flex w-full flex-col gap-0.5">
              <SkeletonText className="mx-1 my-1 w-10 system-sm-medium" />
              <SkeletonText className="mx-1 my-0.5 w-44 text-[14px]/5" />
            </div>
            <div className="flex w-full flex-col gap-0.5">
              <SkeletonText className="mx-1 my-1 w-20 system-sm-medium" />
              <div className="px-1 py-0.5">
                <SkeletonText className="w-full text-[14px]/5" />
                <SkeletonText className="w-1/2 text-[14px]/5" />
              </div>
            </div>
            {canEdit && <Skeleton className="mx-1 h-6 w-28 rounded-md" />}
          </div>
          <div className="border-t border-divider-subtle px-3 pt-5 pb-2">
            <SkeletonText className="w-full text-[14px]/6" />
            <SkeletonText className="w-11/12 text-[14px]/6" />
            <SkeletonText className="w-4/5 text-[14px]/6" />
          </div>
        </div>
      </div>
    </div>
  )
}

export function SkillBuilderSkeleton() {
  return (
    <SkillBuilderPanelFrame
      actions={
        <div className="flex h-8 items-center gap-1">
          <span className="flex size-8 items-center justify-center">
            <Skeleton className="size-4" />
          </span>
          <span aria-hidden className="flex h-8 w-2.25 items-center justify-center">
            <span className="h-3.5 w-px bg-divider-subtle" />
          </span>
          <span className="flex size-8 items-center justify-center">
            <Skeleton className="size-4" />
          </span>
        </div>
      }
    >
      <div className="relative min-h-0 flex-1 px-5 pt-4">
        <SkeletonText className="w-full text-[14px]/5" />
        <SkeletonText className="w-1/3 text-[14px]/5" />
        <div className="mt-2 flex h-7 items-center gap-3.5 px-1">
          <Skeleton className="size-4" />
          <Skeleton className="size-4" />
          <Skeleton className="size-4" />
        </div>
      </div>
      <div className="relative shrink-0 px-4 pt-3 pb-4">
        <div className="rounded-xl border border-components-chat-input-border bg-background-default p-3 shadow-lg">
          <div className="h-6">
            <SkeletonText className="w-40 body-md-regular" />
          </div>
          <div className="mt-3 flex min-h-8 items-center justify-between gap-2">
            <div className="flex min-w-0 items-center gap-px">
              <BuilderModelSelectorSkeleton />
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <span className="flex size-8 items-center justify-center">
                <Skeleton className="size-4" />
              </span>
              <Skeleton className="size-8 rounded-lg" />
            </div>
          </div>
        </div>
      </div>
    </SkillBuilderPanelFrame>
  )
}
