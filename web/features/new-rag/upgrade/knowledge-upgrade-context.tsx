'use client'

import type { KnowledgeFsUpgradeJobResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { ReactNode, RefObject } from 'react'
import type { KnowledgeUpgrade } from './knowledge-upgrade-context-value'
import type { DatasetCardItem } from '@/app/components/datasets/list/dataset-card/types'
import { AlertDialog, createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useState } from 'react'
import { consoleQuery } from '@/service/console'
import { KnowledgeUpgradeContext } from './knowledge-upgrade-context-value'
import { KnowledgeUpgradeDialogContent } from './knowledge-upgrade-dialog'

type UpgradeCandidate = {
  dataset: DatasetCardItem
  finalFocus?: RefObject<HTMLElement | null>
}

export function KnowledgeUpgradeProvider({
  children,
  onUpgradeStarted,
}: {
  children: ReactNode
  onUpgradeStarted: () => void
}) {
  const queryClient = useQueryClient()
  const [upgradeDialog] = useState(() => createAlertDialogHandle<UpgradeCandidate>())
  const [upgrades, setUpgrades] = useState<KnowledgeUpgrade[]>([])
  const dismissUpgrade = useCallback((jobId: string) => {
    setUpgrades((current) => current.filter((entry) => entry.job.id !== jobId))
  }, [])
  const settleUpgrade = useCallback((upgrade: KnowledgeUpgrade) => {
    setUpgrades((current) => {
      const existingIndex = current.findIndex((entry) => entry.job.id === upgrade.job.id)
      if (existingIndex === -1) return [upgrade, ...current]

      return current.map((entry, index) => (index === existingIndex ? upgrade : entry))
    })
  }, [])

  const handleStarted = (dataset: DatasetCardItem, job: KnowledgeFsUpgradeJobResponse) => {
    setUpgrades((current) => [
      { canRetry: false, dataset, job },
      ...current.filter((entry) => entry.dataset.id !== dataset.id),
    ])
    upgradeDialog.close()
    onUpgradeStarted()
  }

  return (
    <KnowledgeUpgradeContext
      value={{
        dismissUpgrade,
        enabled: true,
        upgrades,
        requestUpgrade: (dataset, finalFocus) =>
          upgradeDialog.openWithPayload({ dataset, finalFocus }),
        settleUpgrade,
      }}
    >
      {children}
      <AlertDialog
        handle={upgradeDialog}
        onOpenChange={(open, details) => {
          if (
            !open &&
            details.reason !== 'imperative-action' &&
            queryClient.isMutating({
              mutationKey: consoleQuery.datasets.byDatasetId.knowledgeFsUpgrades.post.mutationKey(),
            }) > 0
          )
            details.cancel()
        }}
      >
        {({ payload }) =>
          payload && (
            <KnowledgeUpgradeDialogContent
              dataset={payload.dataset}
              finalFocus={payload.finalFocus}
              onStarted={handleStarted}
            />
          )
        }
      </AlertDialog>
    </KnowledgeUpgradeContext>
  )
}
