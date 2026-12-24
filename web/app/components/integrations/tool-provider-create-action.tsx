import type { ToolCategory } from './routes'
import type { ToolWithProvider } from '@/app/components/workflow/types'
import { NewMCPButton } from '@/app/components/tools/mcp/create-card'
import { NewCustomToolButton } from '@/app/components/tools/provider/custom-create-card'

type ToolProviderCreateActionProps = {
  activeTab: ToolCategory
  hasCategoryCollections: boolean
  isCollectionListLoading: boolean
  onMCPProviderCreated: (providerId: string) => void
}

const ToolProviderCreateAction = ({
  activeTab,
  hasCategoryCollections,
  isCollectionListLoading,
  onMCPProviderCreated,
}: ToolProviderCreateActionProps) => {
  if (activeTab === 'mcp')
    return (
      <NewMCPButton
        handleCreate={(provider: ToolWithProvider) => onMCPProviderCreated(provider.id)}
      />
    )

  if (activeTab === 'api' && !isCollectionListLoading && hasCategoryCollections)
    return <NewCustomToolButton />

  return null
}

export default ToolProviderCreateAction
