import { getErrorMessage } from '@dify/web-sdk/console'
import { toast } from '@dify/web-sdk/notifications'
import { Button } from '@langgenius/dify-ui/button'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router'
import { newKnowledgeDocumentDetailPath } from '../routes'

export function ChatCitationKnowledgeFsActionSlot({
  className,
  source,
}: {
  source: {
    dataset_id: string
    document_asset_id?: string | null
    document_id: string
    document_revision?: number | null
    document_version?: number | null
    segment_id: string
  }
  className: string
}) {
  const { t } = useTranslation(['knowledgeCitation', 'common'])
  const navigate = useNavigate()
  const [isResolving, setIsResolving] = useState(false)

  if (typeof source.document_revision === 'number') {
    return (
      <Link
        to={newKnowledgeDocumentDetailPath(source.dataset_id, source.document_id, {
          chunkId: source.segment_id,
          revision: source.document_revision,
        })}
        className={className}
      >
        {t(($) => $['chat.citation.linkToDataset'], { ns: 'common' })}
        <i className="ms-1 i-custom-vender-line-arrows-arrow-up-right size-3" aria-hidden />
      </Link>
    )
  }

  const handleOpen = async () => {
    if (isResolving) return
    setIsResolving(true)
    try {
      const { resolveLogicalDocumentCitation } = await import('@dify/web-sdk/datasets')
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
    } finally {
      setIsResolving(false)
    }
  }

  return (
    <Button
      variant="ghost-accent"
      size="sm"
      className={className}
      loading={isResolving}
      onClick={() => void handleOpen()}
    >
      {t(($) => $['chat.citation.linkToDataset'], { ns: 'common' })}
      {!isResolving && (
        <i className="i-custom-vender-line-arrows-arrow-up-right size-3" aria-hidden />
      )}
    </Button>
  )
}
