import type { NotionPage } from '@/models/common'
import type { CrawlResultItem } from '@/models/datasets'
import { useRef, useState } from 'react'

type PreviewState = {
  currentFile: File | undefined
  currentNotionPage: NotionPage | undefined
  currentWebsite: CrawlResultItem | undefined
}

type PreviewActions = {
  showFilePreview: (file: File) => void
  hideFilePreview: (restoreFocus?: boolean) => void
  showNotionPagePreview: (page: NotionPage) => void
  hideNotionPagePreview: () => void
  showWebsitePreview: (website: CrawlResultItem) => void
  hideWebsitePreview: () => void
}

type UsePreviewStateReturn = PreviewState & PreviewActions

/**
 * Custom hook for managing preview state across different data source types.
 * Handles file, notion page, and website preview visibility.
 */
function usePreviewState(): UsePreviewStateReturn {
  const filePreviewTrigger = useRef<HTMLElement | null>(null)
  const [currentFile, setCurrentFile] = useState<File | undefined>()
  const [currentNotionPage, setCurrentNotionPage] = useState<NotionPage | undefined>()
  const [currentWebsite, setCurrentWebsite] = useState<CrawlResultItem | undefined>()

  const showFilePreview = (file: File) => {
    filePreviewTrigger.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null
    setCurrentFile(file)
  }

  const hideFilePreview = (restoreFocus = false) => {
    setCurrentFile(undefined)
    if (restoreFocus && filePreviewTrigger.current?.isConnected) filePreviewTrigger.current.focus()
    filePreviewTrigger.current = null
  }

  const showNotionPagePreview = (page: NotionPage) => {
    setCurrentNotionPage(page)
  }

  const hideNotionPagePreview = () => {
    setCurrentNotionPage(undefined)
  }

  const showWebsitePreview = (website: CrawlResultItem) => {
    setCurrentWebsite(website)
  }

  const hideWebsitePreview = () => {
    setCurrentWebsite(undefined)
  }

  return {
    currentFile,
    currentNotionPage,
    currentWebsite,
    showFilePreview,
    hideFilePreview,
    showNotionPagePreview,
    hideNotionPagePreview,
    showWebsitePreview,
    hideWebsitePreview,
  }
}

export default usePreviewState
