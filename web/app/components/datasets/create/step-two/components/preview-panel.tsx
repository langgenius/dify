'use client'

import type { IndexingEstimateResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { SheetContentProps } from '@langgenius/dify-ui/sheet'
import type { ParentChildConfig } from '../hooks/use-segmentation-state'
import type { DataSourceType } from '@/models/datasets'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { useTranslation } from 'react-i18next'
import {
  SkeletonContainer,
  SkeletonPoint,
  SkeletonRectangle,
  SkeletonRow,
} from '@/app/components/base/skeleton'
import { FULL_DOC_PREVIEW_LENGTH } from '@/config'
import { ChunkingMode } from '@/models/datasets'
import { ChunkContainer, QAPreview } from '../../../chunk'
import PreviewDocumentPicker from '../../../common/document-picker/preview-document-picker'
import SummaryLabel from '../../../documents/detail/completed/common/summary-label'
import { PreviewSlice } from '../../../formatted-text/flavours/preview-slice'
import { FormattedText } from '../../../formatted-text/formatted'
import PreviewContainer from '../../../preview/container'

type PreviewPanelProps = {
  // State
  isBelowSm: boolean
  isOpen: boolean
  onClose: () => void
  finalFocus?: SheetContentProps['finalFocus']
  dataSourceType: DataSourceType
  currentDocForm: ChunkingMode
  estimate?: IndexingEstimateResponse
  parentChildConfig: ParentChildConfig
  isSetting?: boolean
  // Picker
  pickerFiles: Array<{ id: string; name: string; extension: string }>
  pickerValue?: { id: string; name: string; extension: string }
  // Mutation state
  isIdle: boolean
  isPending: boolean
  // Actions
  onPickerChange: (selected: { id: string; name: string }) => void
}

export const PreviewPanel = ({
  isBelowSm,
  isOpen,
  onClose,
  finalFocus,
  dataSourceType: _dataSourceType,
  currentDocForm,
  estimate,
  parentChildConfig,
  isSetting,
  pickerFiles,
  pickerValue,
  isIdle,
  isPending,
  onPickerChange,
}: PreviewPanelProps) => {
  const { t } = useTranslation(['common', 'datasetCreation'])

  const previewContent = (
    <>
      <div role="status" aria-atomic="true" className="sr-only">
        {isPending
          ? t(($) => $.loading, { ns: 'common' })
          : estimate
            ? t(($) => $['stepTwo.previewChunkCount'], {
                ns: 'datasetCreation',
                count: estimate.total_segments ?? estimate.qa_preview?.length ?? 0,
              })
            : ''}
      </div>
      <PreviewContainer
        header={
          <div>
            {!isBelowSm && (
              <h2 className="mb-1 px-1 system-2xs-semibold-uppercase text-text-accent uppercase">
                {t(($) => $['stepTwo.preview'], { ns: 'datasetCreation' })}
              </h2>
            )}
            <div className="flex min-w-0 flex-wrap items-center gap-1">
              <PreviewDocumentPicker
                files={pickerFiles}
                onChange={onPickerChange}
                value={isSetting ? pickerFiles[0] : pickerValue}
              />
              {currentDocForm !== ChunkingMode.qa && (
                <Badge>
                  {t(($) => $['stepTwo.previewChunkCount'], {
                    ns: 'datasetCreation',
                    count: estimate?.total_segments || 0,
                  })}
                </Badge>
              )}
            </div>
          </div>
        }
        className={cn(
          'relative flex min-w-0',
          isBelowSm ? 'min-h-0 w-full flex-1 px-4 pt-2 pb-4' : 'h-full w-1/2 shrink-0 p-4 pe-0',
        )}
        mainClassName={cn('space-y-6 wrap-break-word', isBelowSm && 'overscroll-contain')}
      >
        {/* QA Preview */}
        {currentDocForm === ChunkingMode.qa &&
          estimate?.qa_preview &&
          estimate.qa_preview.map((item, index) => (
            <ChunkContainer
              key={item.question}
              label={`Chunk-${index + 1}`}
              characterCount={item.question.length + item.answer.length}
            >
              <QAPreview qa={item} />
            </ChunkContainer>
          ))}

        {/* Text Preview */}
        {currentDocForm === ChunkingMode.text &&
          estimate?.preview &&
          estimate.preview.map((item, index) => (
            <ChunkContainer
              key={item.content}
              label={`Chunk-${index + 1}`}
              characterCount={item.content.length}
            >
              {item.content}
              {item.summary && <SummaryLabel summary={item.summary} />}
            </ChunkContainer>
          ))}

        {/* Parent-Child Preview */}
        {currentDocForm === ChunkingMode.parentChild &&
          estimate?.preview &&
          estimate.preview.map((item, index) => {
            const indexForLabel = index + 1
            const childChunks =
              parentChildConfig.chunkForContext === 'full-doc'
                ? (item.child_chunks ?? []).slice(0, FULL_DOC_PREVIEW_LENGTH)
                : (item.child_chunks ?? [])
            return (
              <ChunkContainer
                key={item.content}
                label={`Chunk-${indexForLabel}`}
                characterCount={item.content.length}
              >
                <FormattedText>
                  {childChunks.map((child, childIndex) => {
                    const childIndexForLabel = childIndex + 1
                    return (
                      <PreviewSlice
                        key={`C-${childIndexForLabel}-${child}`}
                        label={`C-${childIndexForLabel}`}
                        text={child}
                        tooltip={`Child-chunk-${childIndexForLabel} · ${child.length} Characters`}
                        labelInnerClassName="text-[10px] font-semibold align-bottom leading-7"
                        dividerClassName="leading-7"
                      />
                    )
                  })}
                </FormattedText>
                {item.summary && <SummaryLabel summary={item.summary} />}
              </ChunkContainer>
            )
          })}

        {/* Idle State */}
        {isIdle && (
          <div className="flex size-full items-center justify-center">
            <div className="flex flex-col items-center justify-center gap-3">
              <span
                aria-hidden="true"
                className="i-ri-search-eye-line size-10 text-text-empty-state-icon"
              />
              <p className="text-sm text-text-tertiary">
                {t(($) => $['stepTwo.previewChunkTip'], { ns: 'datasetCreation' })}
              </p>
            </div>
          </div>
        )}

        {/* Loading State */}
        {isPending && (
          <div className="space-y-6">
            {Array.from({ length: 10 }, (_, i) => (
              <SkeletonContainer key={i}>
                <SkeletonRow>
                  <SkeletonRectangle className="w-20" />
                  <SkeletonPoint />
                  <SkeletonRectangle className="w-24" />
                </SkeletonRow>
                <SkeletonRectangle className="w-full" />
                <SkeletonRectangle className="w-full" />
                <SkeletonRectangle className="w-full max-w-105.5" />
              </SkeletonContainer>
            ))}
          </div>
        )}
      </PreviewContainer>
    </>
  )

  if (isBelowSm) {
    return (
      <Sheet
        open={isOpen}
        onOpenChange={(open) => {
          if (!open) onClose()
        }}
      >
        <SheetContent finalFocus={finalFocus} className="w-96">
          <SheetHeader>
            <SheetTitle>{t(($) => $['stepTwo.preview'], { ns: 'datasetCreation' })}</SheetTitle>
            <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
          </SheetHeader>
          <div className="flex min-h-0 flex-1 flex-col">{previewContent}</div>
        </SheetContent>
      </Sheet>
    )
  }

  return previewContent
}
