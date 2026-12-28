import { useAtomValue } from 'jotai'
import { useCallback } from 'react'
import { getWorkspacePluginIconUrl } from '@/app/components/plugins/utils'
import { currentWorkspaceIdAtom } from '@/context/workspace-state'

const useGetIcon = () => {
  const currentWorkspaceId = useAtomValue(currentWorkspaceIdAtom)
  const getIconUrl = useCallback(
    (fileName: string) => getWorkspacePluginIconUrl(fileName, currentWorkspaceId) ?? '',
    [currentWorkspaceId],
  )

  return {
    getIconUrl,
  }
}

export default useGetIcon
