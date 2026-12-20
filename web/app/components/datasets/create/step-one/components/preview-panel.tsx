'use client'

import type { NotionPage } from '@/models/common'
import type { CrawlResultItem } from '@/models/datasets'
import FilePreview from '../../file-preview'
import NotionPagePreview from '../../notion-page-preview'
import WebsitePreview from '../../website/preview'

type PreviewPanelProps = {
  currentFile: File | undefined
  currentNotionPage: NotionPage | undefined
  currentWebsite: CrawlResultItem | undefined
  notionCredentialId: string
  hideFilePreview: () => void
  hideNotionPagePreview: () => void
  hideWebsitePreview: () => void
}

/**
 * Right panel component for displaying file, notion page, or website previews.
 */
function PreviewPanel({
  currentFile,
  currentNotionPage,
  currentWebsite,
  notionCredentialId,
  hideFilePreview,
  hideNotionPagePreview,
  hideWebsitePreview,
}: PreviewPanelProps) {
  return (
    <div className="w-full min-w-0 xl:h-full xl:w-1/2 xl:overflow-y-auto">
      {currentFile && <FilePreview file={currentFile} hidePreview={hideFilePreview} />}
      {currentNotionPage && (
        <NotionPagePreview
          currentPage={currentNotionPage}
          hidePreview={hideNotionPagePreview}
          notionCredentialId={notionCredentialId}
        />
      )}
      {currentWebsite && (
        <WebsitePreview payload={currentWebsite} hidePreview={hideWebsitePreview} />
      )}
    </div>
  )
}

export default PreviewPanel
