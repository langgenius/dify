import type { MouseEvent } from 'react'
import type { Resources } from './index'
import { Button } from '@langgenius/dify-ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useMutation } from '@tanstack/react-query'
import { Fragment, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router'
import FileIcon from '@/app/components/base/file-icon'
import { toast } from '@/app/notifications'
import { newKnowledgeDocumentDetailPath } from '@/features/new-rag/routes'
import { consoleQuery } from '@/service/console'
import { resolveLogicalDocumentCitation } from '@/service/knowledge-fs/document-citation'
import { downloadUrl } from '@/utils/download'
import { getErrorMessage } from '@/utils/error-message'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import ProgressTooltip from './progress-tooltip'
import Tooltip from './tooltip'

type PopupProps = {
  data: Resources
  showHitInfo?: boolean
}

const sourceActionClassName =
  'hidden h-4.5 items-center rounded-none bg-transparent p-0 text-xs text-text-accent group-hover:flex hover:bg-transparent'

function LegacyKnowledgeFSOpenAction({ source }: { source: Resources['sources'][number] }) {
  const { t } = useTranslation(['knowledgeCitation', 'common'])
  const navigate = useNavigate()
  const [isResolving, setIsResolving] = useState(false)

  const handleOpen = async () => {
    if (isResolving) return
    setIsResolving(true)
    return await runWithCleanup(
      async () => {
        try {
          const citation = await resolveLogicalDocumentCitation({
            documentAssetId: source.document_asset_id ?? source.document_id,
            documentVersion: source.document_version ?? undefined,
            knowledgeSpaceId: source.dataset_id,
          })
          if (!citation) {
            toast.error(t(($) => $.documentNotFoundDescription, { ns: 'knowledgeCitation' }))
            return
          }
          void navigate(
            newKnowledgeDocumentDetailPath(source.dataset_id, citation.documentId, {
              chunkId: source.segment_id,
              revision: citation.revision,
            }),
          )
        } catch (error) {
          toast.error(
            getErrorMessage(error) ??
              t(($) => $.documentLoadErrorDescription, { ns: 'knowledgeCitation' }),
          )
        }
      },
      () => {
        setIsResolving(false)
      },
    )
  }

  return (
    <Button
      variant="ghost-accent"
      size="sm"
      className={sourceActionClassName}
      loading={isResolving}
      onClick={handleOpen}
    >
      {t(($) => $['chat.citation.linkToDataset'], { ns: 'common' })}
      {!isResolving && (
        <i className="i-custom-vender-line-arrows-arrow-up-right size-3" aria-hidden />
      )}
    </Button>
  )
}

function SourceOpenAction({ source }: { source: Resources['sources'][number] }) {
  const { t } = useTranslation(['common'])
  const label = t(($) => $['chat.citation.linkToDataset'], { ns: 'common' })

  if (source.data_source_type !== 'knowledge_fs') {
    return (
      <Link
        to={`/datasets/${source.dataset_id}/documents/${source.document_id}`}
        className={sourceActionClassName}
      >
        {label}
        <i className="ms-1 i-custom-vender-line-arrows-arrow-up-right size-3" aria-hidden />
      </Link>
    )
  }

  if (typeof source.document_revision !== 'number')
    return <LegacyKnowledgeFSOpenAction source={source} />

  return (
    <Link
      to={newKnowledgeDocumentDetailPath(source.dataset_id, source.document_id, {
        chunkId: source.segment_id,
        revision: source.document_revision,
      })}
      className={sourceActionClassName}
    >
      {label}
      <i className="ms-1 i-custom-vender-line-arrows-arrow-up-right size-3" aria-hidden />
    </Link>
  )
}

const Popup = ({ data, showHitInfo = false }: PopupProps) => {
  const { t } = useTranslation(['common'])
  const fileType =
    data.dataSourceType !== 'notion' ? /\.([^.]*)$/.exec(data.documentName)?.[1] || '' : 'notion'

  const { mutateAsync: downloadDocument, isPending: isDownloading } = useMutation(
    consoleQuery.datasets.byDatasetId.documents.byDocumentId.download.get.mutationOptions(),
  )

  const handleDownloadUploadFile = async (e: MouseEvent<HTMLElement>) => {
    e.preventDefault()
    e.stopPropagation()

    const isUploadFile = data.dataSourceType === 'upload_file' || data.dataSourceType === 'file'
    const datasetId = data.sources?.[0]?.dataset_id
    const documentId = data.documentId || data.sources?.[0]?.document_id
    if (!isUploadFile || !datasetId || !documentId || isDownloading) return

    try {
      // Finish the requested download even if the citation unmounts while fetching its URL.
      const res = await downloadDocument({
        params: { dataset_id: datasetId, document_id: documentId },
      })
      if (res?.url) downloadUrl({ url: res.url, fileName: data.documentName })
    } catch {
      // The mutation cache reports the error; allow retry without an unhandled rejection.
    }
  }

  return (
    <Popover>
      <PopoverTrigger
        nativeButton={false}
        render={
          <div
            data-testid="popup-trigger"
            className="flex h-7 max-w-60 items-center rounded-lg bg-components-button-secondary-bg px-2"
          >
            <FileIcon type={fileType} className="me-1 size-4 shrink-0" />
            <div className="truncate text-xs text-text-tertiary">{data.documentName}</div>
          </div>
        }
      />
      <PopoverContent
        side="top"
        align="start"
        alignOffset={-2}
        className="border-none bg-transparent shadow-none"
      >
        <div
          data-testid="popup-content"
          className="max-w-90 rounded-xl bg-background-section-burn shadow-lg backdrop-blur-[5px]"
        >
          <div className="px-4 pt-3 pb-2">
            <div className="flex h-4.5 items-center">
              <FileIcon type={fileType} className="me-1 size-4 shrink-0" />
              <div className="truncate system-xs-medium text-text-tertiary">
                {(data.dataSourceType === 'upload_file' || data.dataSourceType === 'file') &&
                !!data.sources?.[0]?.dataset_id &&
                !!(data.documentId || data.sources?.[0]?.document_id) ? (
                  <button
                    type="button"
                    className="truncate border-none bg-transparent p-0 text-start text-text-tertiary hover:underline"
                    onClick={handleDownloadUploadFile}
                    disabled={isDownloading}
                  >
                    {data.documentName}
                  </button>
                ) : (
                  data.documentName
                )}
              </div>
            </div>
          </div>
          <div className="max-h-112.5 overflow-y-auto rounded-lg bg-components-panel-bg px-4 py-0.5">
            <div className="w-full">
              {data.sources.map((source, index) => {
                const itemKey = source.document_id
                  ? `${source.document_id}-${source.segment_position ?? index}`
                  : (source.index_node_hash ?? `${data.documentId ?? 'doc'}-${index}`)
                return (
                  <Fragment key={itemKey}>
                    <div data-testid="popup-source-item" className="group py-3">
                      <div className="mb-2 flex items-center justify-between">
                        <div className="flex h-5 items-center rounded-md border border-divider-subtle px-1.5">
                          {/* replaced svg component with tailwind icon class per lint rule */}
                          <i
                            className="me-0.5 i-custom-vender-line-general-hash-02 size-3 text-text-quaternary"
                            aria-hidden
                          />
                          <div
                            data-testid="popup-segment-position"
                            className="text-[11px] font-medium text-text-tertiary"
                          >
                            {source.segment_position || index + 1}
                          </div>
                        </div>
                        {showHitInfo && <SourceOpenAction source={source} />}
                      </div>
                      <div
                        data-testid="popup-source-content"
                        className="text-[13px] wrap-break-word text-text-secondary"
                      >
                        {source.content}
                      </div>
                      {showHitInfo && (
                        <div
                          data-testid="popup-hit-info"
                          className="mt-2 flex flex-wrap items-center system-xs-medium text-text-quaternary"
                        >
                          <Tooltip
                            text={t(($) => $['chat.citation.characters'], { ns: 'common' })}
                            data={source.word_count}
                            icon={
                              <i
                                className="me-1 i-custom-vender-line-editor-type-square size-3"
                                aria-hidden
                              />
                            }
                          />
                          <Tooltip
                            text={t(($) => $['chat.citation.hitCount'], { ns: 'common' })}
                            data={source.hit_count}
                            icon={
                              <i
                                className="me-1 i-custom-vender-line-general-target-04 size-3"
                                aria-hidden
                              />
                            }
                          />
                          <Tooltip
                            text={t(($) => $['chat.citation.vectorHash'], { ns: 'common' })}
                            data={source.index_node_hash?.substring(0, 7)}
                            icon={
                              <i
                                className="me-1 i-custom-vender-line-editor-bezier-curve-03 size-3"
                                aria-hidden
                              />
                            }
                          />
                          {!!source.score && (
                            <ProgressTooltip data={Number(source.score.toFixed(2))} />
                          )}
                        </div>
                      )}
                    </div>
                    {index !== data.sources.length - 1 && (
                      <div
                        data-testid="popup-source-divider"
                        className="my-1 h-px bg-divider-regular"
                      />
                    )}
                  </Fragment>
                )
              })}
            </div>
          </div>
        </div>
      </PopoverContent>
    </Popover>
  )
}

export default Popup
