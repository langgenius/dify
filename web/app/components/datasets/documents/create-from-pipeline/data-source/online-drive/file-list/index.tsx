import type { OnlineDriveFile } from '@/models/pipeline'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useState } from 'react'
import Header from './header'
import List from './list'

type FileListProps = {
  fileList: OnlineDriveFile[]
  selectedFileIds: string[]
  breadcrumbs: string[]
  keywords: string
  bucket: string
  isInPipeline: boolean
  resetKeywords: () => void
  updateKeywords: (keywords: string) => void
  searchResultsLength: number
  handleSelectFile: (file: OnlineDriveFile) => void
  handleOpenFolder: (file: OnlineDriveFile) => void
  isLoading: boolean
  supportBatchUpload: boolean
}

const FileList = ({
  fileList,
  selectedFileIds,
  breadcrumbs,
  keywords,
  bucket,
  resetKeywords,
  updateKeywords,
  searchResultsLength,
  handleSelectFile,
  handleOpenFolder,
  isInPipeline,
  isLoading,
  supportBatchUpload,
}: FileListProps) => {
  const [inputValue, setInputValue] = useState(keywords)

  const updateKeywordsTimeout = useTimeout()

  const handleResetKeywords = () => {
    updateKeywordsTimeout.clear()
    setInputValue('')
    resetKeywords()
  }

  const handleSearchValueChange = (keywords: string) => {
    if (!keywords) {
      handleResetKeywords()
      return
    }

    setInputValue(keywords)
    updateKeywordsTimeout.start(500, () => {
      updateKeywords(keywords)
    })
  }

  return (
    <div className="flex h-100 flex-col overflow-hidden rounded-xl border border-components-panel-border bg-components-panel-bg shadow-xs shadow-shadow-shadow-3">
      <Header
        breadcrumbs={breadcrumbs}
        inputValue={inputValue}
        keywords={keywords}
        bucket={bucket}
        isInPipeline={isInPipeline}
        onSearchValueChange={handleSearchValueChange}
        searchResultsLength={searchResultsLength}
      />
      <List
        fileList={fileList}
        selectedFileIds={selectedFileIds}
        keywords={keywords}
        handleResetKeywords={handleResetKeywords}
        handleOpenFolder={handleOpenFolder}
        handleSelectFile={handleSelectFile}
        isLoading={isLoading}
        supportBatchUpload={supportBatchUpload}
      />
    </div>
  )
}

export default FileList
