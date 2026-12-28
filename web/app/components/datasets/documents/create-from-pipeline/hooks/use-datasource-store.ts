import { useShallow } from 'zustand/react/shallow'
import { CrawlStep } from '@/models/datasets'
import { useDataSourceStore, useDataSourceStoreWithSelector } from '../data-source/store'

/**
 * Hook for local file datasource store operations
 */
export const useLocalFile = () => {
  const { localFileList, currentLocalFile } = useDataSourceStoreWithSelector(
    useShallow((state) => ({
      localFileList: state.localFileList,
      currentLocalFile: state.currentLocalFile,
    })),
  )
  const dataSourceStore = useDataSourceStore()

  const allFileLoaded = localFileList.length > 0 && localFileList.every((file) => file.file.id)

  const hidePreviewLocalFile = () => {
    const { setCurrentLocalFile } = dataSourceStore.getState()
    setCurrentLocalFile(undefined)
  }

  return {
    localFileList,
    allFileLoaded,
    currentLocalFile,
    hidePreviewLocalFile,
  }
}

/**
 * Hook for online document datasource store operations
 */
export const useOnlineDocument = () => {
  const { onlineDocuments, currentDocument } = useDataSourceStoreWithSelector(
    useShallow((state) => ({
      onlineDocuments: state.onlineDocuments,
      currentDocument: state.currentDocument,
    })),
  )
  const dataSourceStore = useDataSourceStore()

  const hidePreviewOnlineDocument = () => {
    const { setCurrentDocument } = dataSourceStore.getState()
    setCurrentDocument(undefined)
  }

  const clearOnlineDocumentData = () => {
    const { setSearchValue, setSelectedPagesId, setOnlineDocuments, setCurrentDocument } =
      dataSourceStore.getState()
    setSearchValue('')
    setSelectedPagesId(new Set())
    setOnlineDocuments([])
    setCurrentDocument(undefined)
  }

  return {
    onlineDocuments,
    currentDocument,
    hidePreviewOnlineDocument,
    clearOnlineDocumentData,
  }
}

/**
 * Hook for website crawl datasource store operations
 */
export const useWebsiteCrawl = () => {
  const { websitePages, currentWebsite } = useDataSourceStoreWithSelector(
    useShallow((state) => ({
      websitePages: state.websitePages,
      currentWebsite: state.currentWebsite,
    })),
  )
  const dataSourceStore = useDataSourceStore()

  const hideWebsitePreview = () => {
    const { setCurrentWebsite, setPreviewIndex } = dataSourceStore.getState()
    setCurrentWebsite(undefined)
    setPreviewIndex(-1)
  }

  const clearWebsiteCrawlData = () => {
    const { setStep, setCrawlResult, setWebsitePages, setPreviewIndex, setCurrentWebsite } =
      dataSourceStore.getState()
    setStep(CrawlStep.init)
    setCrawlResult(undefined)
    setCurrentWebsite(undefined)
    setWebsitePages([])
    setPreviewIndex(-1)
  }

  return {
    websitePages,
    currentWebsite,
    hideWebsitePreview,
    clearWebsiteCrawlData,
  }
}

/**
 * Hook for online drive datasource store operations
 */
export const useOnlineDrive = () => {
  const { onlineDriveFileList, selectedFileIds } = useDataSourceStoreWithSelector(
    useShallow((state) => ({
      onlineDriveFileList: state.onlineDriveFileList,
      selectedFileIds: state.selectedFileIds,
    })),
  )
  const dataSourceStore = useDataSourceStore()

  const selectedOnlineDriveFileList = selectedFileIds.map((id) =>
    onlineDriveFileList.find((item) => item.id === id)!,
  )

  const clearOnlineDriveData = () => {
    const { setOnlineDriveFileList, setBucket, setPrefix, setKeywords, setSelectedFileIds } =
      dataSourceStore.getState()
    setOnlineDriveFileList([])
    setBucket('')
    setPrefix([])
    setKeywords('')
    setSelectedFileIds([])
  }

  return {
    onlineDriveFileList,
    selectedFileIds,
    selectedOnlineDriveFileList,
    clearOnlineDriveData,
  }
}
