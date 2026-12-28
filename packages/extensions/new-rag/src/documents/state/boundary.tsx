import type { ReactNode } from 'react'
import {
  DatasetACLPermission,
  datasetDefaultPermissionKeysAtom,
  hasPermission,
  workspacePermissionKeysErrorAtom,
  workspacePermissionKeysLoadingAtom,
} from '@dify/web-sdk/state'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useAtomValueRawSync } from 'jotai'
import { ScopeProvider } from 'jotai-scope'
import { useHydrateAtoms } from 'jotai/utils'
import { useKnowledgeSpace } from '../../space/context'
import {
  documentRequestSearchAtom,
  documentsDownloadPermissionAtom,
  documentSearchAtom,
  documentsKnowledgeSpaceIdAtom,
  documentsSpaceContextAtom,
} from './inputs'
import { documentsScopedAtoms } from './scoped'

function DocumentsInputs({
  children,
  knowledgeSpaceId,
}: {
  children: ReactNode
  knowledgeSpaceId: string
}) {
  const spaceContext = useKnowledgeSpace()
  const search = useAtomValueRawSync(documentSearchAtom).trim()
  const debouncedSearch = useDebouncedValue(search, 300)
  const permissionKeys = useAtomValueRawSync(datasetDefaultPermissionKeysAtom)
  const permissionsLoading = useAtomValueRawSync(workspacePermissionKeysLoadingAtom)
  const permissionsError = useAtomValueRawSync(workspacePermissionKeysErrorAtom)
  const canDownload =
    !permissionsLoading &&
    !permissionsError &&
    hasPermission(permissionKeys, DatasetACLPermission.DocumentDownload)
  useHydrateAtoms(
    [
      [documentRequestSearchAtom, search ? debouncedSearch : ''],
      [documentsKnowledgeSpaceIdAtom, knowledgeSpaceId],
      [documentsSpaceContextAtom, spaceContext],
      [documentsDownloadPermissionAtom, canDownload],
    ],
    {
      dangerouslyForceHydrate: true,
    },
  )

  return children
}

export function DocumentsStateBoundary({
  children,
  knowledgeSpaceId,
}: {
  children: ReactNode
  knowledgeSpaceId: string
}) {
  return (
    <ScopeProvider key={knowledgeSpaceId} atoms={documentsScopedAtoms} name="DocumentsPage">
      <DocumentsInputs knowledgeSpaceId={knowledgeSpaceId}>{children}</DocumentsInputs>
    </ScopeProvider>
  )
}
