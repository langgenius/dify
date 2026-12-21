import { memo } from 'react'
import PluginDependency from '@/app/components/workflow/plugin-dependency'
import { useRagPipelineSearch } from '../hooks/use-rag-pipeline-search'
import PublishToast from './publish-toast'
import RagPipelineHeader from './rag-pipeline-header'

const RagPipelineChildren = () => {
  // Initialize RAG pipeline search functionality
  useRagPipelineSearch()

  return (
    <>
      <PluginDependency />
      <RagPipelineHeader />
      <PublishToast />
    </>
  )
}

export default memo(RagPipelineChildren)
