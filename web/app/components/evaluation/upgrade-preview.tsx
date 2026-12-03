'use client'

import type { EvaluationResourceType } from './types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Select, SelectLabel, SelectTrigger, SelectValue } from '@langgenius/dify-ui/select'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import UpgradeCard from '@/app/components/billing/upgrade-card'
import { useDocLink } from '@/context/i18n'
import MetricSectionEmptyState from './components/metric-section/metric-section-empty-state'
import SectionHeader, { InlineSectionHeader } from './components/section-header'
import { TAB_CLASS_NAME } from './utils'

type EvaluationUpgradePreviewProps = {
  resourceType: EvaluationResourceType
}

/**
 * The Evaluation page as a new configuration looks, for plans without Evaluation. Every Evaluation
 * API rejects those workspaces, so it draws the empty sections itself, calls none of them, and
 * leaves every control disabled; the card under the conditions offers the upgrade.
 */
const EvaluationUpgradePreview = ({ resourceType }: EvaluationUpgradePreviewProps) => {
  const { t } = useTranslation(['evaluation', 'common', 'plugin'])
  const docLink = useDocLink()
  const judgeModelTitleId = useId()
  // Knowledge bases and agents list a fixed set of metrics instead of adding them one by one.
  const canAddMetrics = resourceType === 'apps' || resourceType === 'snippets'

  return (
    <div className="flex h-full min-h-0 flex-col overflow-y-auto bg-background-default xl:flex-row xl:overflow-hidden">
      <div className="shrink-0 xl:min-h-0 xl:flex-1 xl:shrink xl:overflow-y-auto">
        <div className="flex flex-col px-6 py-4 xl:min-h-full xl:max-w-187">
          <SectionHeader
            title={t(($) => $.title)}
            description={
              <>
                {t(($) => $.description)}{' '}
                <a
                  className="text-text-accent"
                  href={docLink('/use-dify/evaluate/run-evaluations')}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {t(($) => $['operation.learnMore'], { ns: 'common' })}
                </a>
              </>
            }
            descriptionClassName="xl:max-w-175"
            action={
              <div className="flex shrink-0 items-center gap-2">
                <Button variant="secondary" disabled>
                  {t(($) => $['operation.reset'], { ns: 'common' })}
                </Button>
                <Button variant="primary" disabled>
                  {t(($) => $['operation.save'], { ns: 'common' })}
                </Button>
              </div>
            }
          />
          <section className="grid grid-cols-2 gap-3 py-4 xl:max-w-175">
            <div className="min-w-0">
              <Select value="ragas" disabled>
                <SelectLabel className="flex min-h-6 items-center system-md-semibold text-text-primary">
                  {t(($) => $['judgeFramework.title'])}
                </SelectLabel>
                <SelectTrigger
                  aria-label={t(($) => $['judgeFramework.title'])}
                  className="mt-1.5 w-full"
                >
                  <SelectValue>{() => 'Ragas'}</SelectValue>
                </SelectTrigger>
              </Select>
            </div>
            <div className="min-w-0">
              <InlineSectionHeader
                title={t(($) => $['judgeModel.title'])}
                titleId={judgeModelTitleId}
                tooltip={t(($) => $['judgeModel.description'])}
              />
              {/* Drawn like the empty model selector, which would otherwise load the workspace's models. */}
              <button
                type="button"
                disabled
                aria-labelledby={judgeModelTitleId}
                className="mt-1.5 flex h-8 w-full min-w-0 cursor-not-allowed items-center gap-0.5 rounded-lg bg-components-input-bg-normal p-1 text-start"
              >
                <span className="flex size-6 items-center justify-center">
                  <span className="flex h-5 w-5 items-center justify-center rounded-md border-[0.5px] border-components-panel-border-subtle bg-background-default-subtle">
                    <span
                      aria-hidden="true"
                      className="i-ri-brain-2-line size-3.5 text-text-quaternary"
                    />
                  </span>
                </span>
                <span className="grow truncate px-1 py-0.75 text-[13px] text-components-input-text-placeholder">
                  {t(($) => $['detailPanel.configureModel'], { ns: 'plugin' })}
                </span>
                <span
                  aria-hidden="true"
                  className="i-ri-arrow-down-s-line size-4 shrink-0 text-text-quaternary"
                />
              </button>
            </div>
          </section>
          <div className="border-b border-divider-subtle xl:max-w-175" />
          <section className="py-4 xl:max-w-175">
            <InlineSectionHeader
              title={t(($) => $['metrics.title'])}
              tooltip={t(($) => $['metrics.description'])}
              docPath="/use-dify/evaluate/metrics"
            />
            <div className="mt-1 space-y-1">
              <MetricSectionEmptyState description={t(($) => $['metrics.description'])} />
              {canAddMetrics && (
                <Button variant="ghost-accent" className="rounded-md px-3 py-2" disabled>
                  <span aria-hidden="true" className="me-1 i-ri-add-line h-4 w-4" />
                  {t(($) => $['metrics.add'])}
                </Button>
              )}
            </div>
          </section>
          <div className="border-b border-divider-subtle xl:max-w-175" />
          <section className="py-4 xl:max-w-175">
            <InlineSectionHeader
              title={t(($) => $['conditions.title'])}
              tooltip={t(($) => $['conditions.description'])}
            />
            <div className="mt-2 space-y-4">
              <div className="rounded-xl bg-background-section px-3 py-3 system-xs-regular text-text-tertiary">
                {t(($) => $['conditions.emptyDescription'])}
              </div>
              <Button variant="ghost-accent" disabled>
                <span aria-hidden="true" className="me-1 i-ri-add-line h-4 w-4" />
                {t(($) => $['conditions.addCondition'])}
              </Button>
            </div>
          </section>
          <UpgradeCard
            className="mt-2 xl:max-w-175"
            title={t(($) => $['upgradePreview.title'])}
            description={t(($) => $['upgradePreview.description'])}
            loc="evaluation-preview"
          />
        </div>
      </div>

      <div className="shrink-0 border-t border-divider-subtle xl:h-auto xl:w-112.5 xl:border-s xl:border-t-0">
        <div className="flex h-full min-h-0 flex-col bg-background-default">
          <div className="px-6 py-4">
            <div className="system-xl-semibold text-text-primary">{t(($) => $['batch.title'])}</div>
            <div className="mt-1 system-sm-regular text-text-tertiary">
              {t(($) => $['batch.description'])}
            </div>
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
          </div>
          <div className="border-b border-divider-subtle px-6">
            <div className="flex gap-4">
              {(['batch.tabs.input-fields', 'batch.tabs.history'] as const).map((key, index) => (
                <div
                  key={key}
                  className={cn(
                    TAB_CLASS_NAME,
                    'flex-none rounded-none border-b-2 px-0 pt-2 pb-2.5 uppercase',
                    index === 0
                      ? 'border-text-accent-secondary text-text-primary'
                      : 'border-transparent text-text-tertiary',
                  )}
                >
                  {t(($) => $[key])}
                </div>
              ))}
            </div>
          </div>
          <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-6 py-4 opacity-50">
            <div>
              <div className="system-md-semibold text-text-primary">
                {t(($) => $['batch.requirementsTitle'])}
              </div>
              <div className="mt-1 system-xs-regular text-text-tertiary">
                {t(($) => $['batch.requirementsDescription'])}
              </div>
            </div>
            <div className="space-y-3">
              <Button variant="secondary" className="w-full justify-center" disabled>
                <span aria-hidden="true" className="me-1 i-ri-download-line h-4 w-4" />
                {t(($) => $['batch.downloadTemplate'])}
              </Button>
              <Button variant="primary" className="w-full justify-center" disabled>
                {t(($) => $['batch.uploadAndRun'])}
              </Button>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

export default EvaluationUpgradePreview
