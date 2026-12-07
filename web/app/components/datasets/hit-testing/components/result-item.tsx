'use client'
import type { HitTestingRecord } from '@dify/contracts/api/console/datasets/types.gen'
import { cn } from '@langgenius/dify-ui/cn'
import { useBoolean } from 'ahooks'
import { memo, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Markdown } from '@/app/components/base/markdown'
import SummaryLabel from '@/app/components/datasets/documents/detail/completed/common/summary-label'
import Tag from '@/app/components/datasets/documents/detail/completed/common/tag'
import ImageList from '../../common/image-list'
import ChildChunkItem from './child-chunks-item'
import { ChunkDetailDialog } from './chunk-detail-dialog'
import { ResultItemMeta } from './result-item-meta'

const i18nPrefix = ''
const INTERACTIVE_SELECTOR =
  'a, button, input, select, textarea, summary, audio, video, [role="button"]'
type ResultItemProps = {
  payload: HitTestingRecord
}

export const ResultItem = memo(({ payload }: ResultItemProps) => {
  const { t } = useTranslation(['datasetHitTesting'])
  const { segment, score, child_chunks, files, summary } = payload
  const data = segment
  const { position, word_count, content, sign_content, keywords } = data
  const isParentChildRetrieval = !!(child_chunks && child_chunks.length > 0)
  const [isFold, { toggle: toggleFold }] = useBoolean(false)

  const [open, setOpen] = useState(false)

  const images = useMemo(() => {
    if (!files) return []
    return files.map((file) => ({
      name: file.name,
      mimeType: file.mime_type,
      sourceUrl: file.source_url,
      size: file.size,
      extension: file.extension,
    }))
  }, [files])

  return (
    // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- Dedicated footer trigger exposes keyboard activation while card-surface clicks open details and ignore nested interactive elements.
    <div
      className={cn('cursor-pointer rounded-xl bg-chat-bubble-bg pt-3 hover:shadow-lg')}
      onClick={(event) => {
        const { target, currentTarget } = event
        if (!(target instanceof Element) || !currentTarget.contains(target)) return
        const interactive = target.closest(INTERACTIVE_SELECTOR)
        if (interactive && currentTarget.contains(interactive)) return
        setOpen(true)
      }}
    >
      {/* Meta info */}
      <ResultItemMeta
        className="px-3"
        labelPrefix={`${isParentChildRetrieval ? 'Parent-' : ''}Chunk`}
        positionId={position}
        wordCount={word_count}
        score={score}
      />

      {/* Main */}
      <div className="mt-1 px-3">
        <Markdown
          className="line-clamp-2"
          content={sign_content || content}
          customDisallowedElements={['input']}
        />
        {images.length > 0 && <ImageList images={images} size="md" className="py-1" />}
        {isParentChildRetrieval && (
          <div className="mt-1">
            <button
              type="button"
              aria-expanded={!isFold}
              className={cn(
                'group inline-flex h-6 items-center space-x-0.5 rounded-lg text-text-secondary select-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-state-accent-solid',
                isFold && 'bg-workflow-process-bg ps-1',
              )}
              onClick={(e) => {
                e.stopPropagation()
                toggleFold()
              }}
            >
              <span
                aria-hidden="true"
                className="i-ri-arrow-down-s-line size-4 group-aria-[expanded=false]:i-ri-arrow-right-s-line group-aria-[expanded=false]:opacity-50 group-aria-[expanded=false]:rtl:rotate-180"
              />
              <span className="text-xs font-semibold uppercase">
                {t(($) => $[`${i18nPrefix}hitChunks`], {
                  ns: 'datasetHitTesting',
                  num: child_chunks.length,
                })}
              </span>
            </button>
            {!isFold && (
              <div className="space-y-2">
                {child_chunks.map((item) => (
                  <div
                    key={item.id}
                    className="ms-1.75 border-s-2 border-text-accent-secondary ps-1.75"
                  >
                    <ChildChunkItem payload={item} isShowAll={false} />
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
        {!isParentChildRetrieval && keywords && keywords.length > 0 && (
          <div className="mt-2 flex flex-wrap">
            {keywords.map((keyword) => (
              <Tag key={keyword} text={keyword} className="me-2" />
            ))}
          </div>
        )}
        {summary && <SummaryLabel summary={summary} className="mt-2" />}
      </div>
      <ChunkDetailDialog payload={payload} open={open} onOpenChange={setOpen} />
    </div>
  )
})
