'use client'

import type { BatchTestTab, EvaluationResourceProps } from '../../types'
import { cn } from '@langgenius/dify-ui/cn'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { isEvaluationRunnable, useEvaluationResource, useEvaluationStore } from '../../store'
import HistoryTab from './history-tab'
import InputFieldsTab from './input-fields-tab'

const BATCH_TABS: BatchTestTab[] = ['input-fields', 'history']

const BatchTestPanel = ({ resourceType, resourceId }: EvaluationResourceProps) => {
  const { t } = useTranslation(['evaluation'])
  const tabLabels: Record<BatchTestTab, string> = {
    'input-fields': t(($) => $['batch.tabs.input-fields']),
    history: t(($) => $['batch.tabs.history']),
  }
  const titleId = useId()
  const resource = useEvaluationResource(resourceType, resourceId)
  const setBatchTab = useEvaluationStore((state) => state.setBatchTab)
  const isRunnable = isEvaluationRunnable(resource)
  const hasBuiltinMetrics = resource.metrics.some((metric) => metric.kind === 'builtin')
  const hasBatchConfig =
    resource.metrics.length > 0 && (!hasBuiltinMetrics || !!resource.judgeModelId)
  const panelClassName = cn(
    'min-h-0 flex-1 overflow-y-auto px-6 py-4',
    !hasBatchConfig && 'opacity-50',
  )

  return (
    <Tabs
      value={resource.activeBatchTab}
      onValueChange={(value) => {
        if (value === 'input-fields' || value === 'history')
          setBatchTab(resourceType, resourceId, value)
      }}
      className="flex h-full min-h-0 flex-col bg-background-default"
    >
      <div className="px-6 py-4">
        <div className="min-w-0">
          <div id={titleId} className="system-xl-semibold text-text-primary">
            {t(($) => $['batch.title'])}
          </div>
          <div className="mt-1 system-sm-regular text-text-tertiary">
            {t(($) => $['batch.description'])}
          </div>
        </div>
        {!hasBatchConfig && (
          <div className="mt-4 rounded-xl border border-divider-subtle bg-components-card-bg p-3">
            <div className="flex items-start gap-3">
              <span
                aria-hidden="true"
                className="mt-0.5 i-ri-alert-fill h-4 w-4 shrink-0 text-text-warning"
              />
              <div className="system-xs-regular text-text-tertiary">
                {t(($) => $['batch.noticeDescription'])}
              </div>
            </div>
          </div>
        )}
      </div>
      <TabsList aria-labelledby={titleId} className="shrink-0 border-b border-divider-subtle px-6">
        {BATCH_TABS.map((tab) => (
          <TabsTab key={tab} value={tab} className="pt-2 pb-2.5 system-sm-medium! uppercase">
            {tabLabels[tab]}
          </TabsTab>
        ))}
        <TabsIndicator />
      </TabsList>
      <TabsPanel value="input-fields" className={panelClassName}>
        <InputFieldsTab
          resourceType={resourceType}
          resourceId={resourceId}
          isPanelReady={hasBatchConfig}
          isRunnable={isRunnable}
        />
      </TabsPanel>
      <TabsPanel value="history" className={panelClassName}>
        <HistoryTab resourceType={resourceType} resourceId={resourceId} />
      </TabsPanel>
    </Tabs>
  )
}

export default BatchTestPanel
