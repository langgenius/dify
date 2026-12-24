import { useAtomValue } from 'jotai'
import { useEffect } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import {
  workspacePermissionKeysAtom,
  workspacePermissionKeysLoadingAtom,
} from '@/context/permission-state'
import { currentWorkspaceIdAtom, currentWorkspaceLoadingAtom } from '@/context/workspace-state'
import { hasPermission } from '@/utils/permission'

const isDatasetCreatePath = (pathname: string) => {
  return (
    pathname === '/datasets/create' ||
    pathname.startsWith('/datasets/create/') ||
    pathname === '/datasets/new/create' ||
    pathname === '/datasets/create-from-pipeline' ||
    pathname.startsWith('/datasets/create-from-pipeline/')
  )
}

const isDatasetExternalConnectPath = (pathname: string) => {
  return pathname === '/datasets/connect' || pathname.startsWith('/datasets/connect/')
}

export default function DatasetsLayout({ children }: { children: React.ReactNode }) {
  const currentWorkspaceId = useAtomValue(currentWorkspaceIdAtom)
  const isLoadingCurrentWorkspace = useAtomValue(currentWorkspaceLoadingAtom)
  const isLoadingWorkspacePermissionKeys = useAtomValue(workspacePermissionKeysLoadingAtom)
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const requiresCreatePermission = isDatasetCreatePath(pathname)
  const requiresExternalConnectPermission = isDatasetExternalConnectPath(pathname)
  const requiresPermissionGuard = requiresCreatePermission || requiresExternalConnectPermission
  const isLoadingAccess = isLoadingCurrentWorkspace || !!isLoadingWorkspacePermissionKeys
  const canCreateDataset = hasPermission(workspacePermissionKeys, 'dataset.create_and_management')
  const canConnectExternalDataset = hasPermission(
    workspacePermissionKeys,
    'dataset.external.connect',
  )
  const shouldRedirectToDatasets =
    requiresPermissionGuard &&
    !isLoadingAccess &&
    !!currentWorkspaceId &&
    ((requiresCreatePermission && !canCreateDataset) ||
      (requiresExternalConnectPermission && !canConnectExternalDataset))

  useEffect(() => {
    if (shouldRedirectToDatasets) void navigate('/datasets', { replace: true })
  }, [shouldRedirectToDatasets, navigate])

  if (requiresPermissionGuard && (isLoadingAccess || !currentWorkspaceId))
    return <LoadingPlaceholder className="h-full" />

  if (shouldRedirectToDatasets) {
    return null
  }

  return children
}
