'use client'

import type { ReactNode } from 'react'
import type { PageFileDropProps } from '@/app/components/base/page-file-drop'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { PageFileDrop } from '@/app/components/base/page-file-drop'
import { toast } from '@/app/notifications'
import { importFormats } from '@/features/dsl-import/import-formats'

type AppImportFileDropProps = Pick<
  Extract<PageFileDropProps, { multiple?: false }>,
  'children' | 'className' | 'disabled' | 'onFileSelect'
>

const { accept } = importFormats.app

/** Accepts one app DSL file or package dropped anywhere on a page that lists apps. */
export function AppImportFileDrop({ onFileSelect, className, ...props }: AppImportFileDropProps) {
  const { t } = useTranslation(['app', 'datasetCreation'], { useSuspense: false })

  return (
    <PageFileDrop
      {...props}
      accept={accept}
      onFileSelect={onFileSelect}
      onFilesReject={(rejections) => {
        toast.error(
          rejections.some(({ reason }) => reason === 'count')
            ? t(($) => $['stepOne.uploader.validation.count'], { ns: 'datasetCreation' })
            : t(($) => $['dslUploader.invalidFileType'], {
                ns: 'app',
                types: accept.replaceAll(',', ', '),
              }),
        )
      }}
      className={cn('group/app-import-drop', className)}
    />
  )
}

/** Tells users they can drop a file on the surrounding `AppImportFileDrop`; highlights while they drag. */
export function AppImportFileDropHint({ children }: { children: ReactNode }) {
  return (
    <div className="flex items-center justify-center gap-2 py-4 text-text-quaternary group-data-dragging/app-import-drop:text-text-accent">
      <span aria-hidden className="i-ri-drag-drop-line size-4" />
      <span className="system-xs-regular">{children}</span>
    </div>
  )
}
