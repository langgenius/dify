import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'

export function useNodePlanLimitMessage() {
  const { t } = useTranslation(['billing'])
  const isWorkspaceManager = useAtomValue(isCurrentWorkspaceManagerAtom)

  return isWorkspaceManager
    ? t(($) => $['planLimit.nodeUpgradeDescription'])
    : t(($) => $['planLimit.nodeContactAdminDescription'])
}
