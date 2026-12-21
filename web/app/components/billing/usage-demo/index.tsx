'use client'

import type { BillingQuota } from '../quota'
import { Badge } from '@langgenius/dify-ui/badge'
import { Meter, MeterIndicator, MeterTrack } from '@langgenius/dify-ui/meter'
import { useTranslation } from 'react-i18next'
import { ALL_PLANS } from '../config'
import TriggerDetails from '../trigger-usage-demo'
import { formatCount, quota as triggerQuota } from '../trigger-usage-demo/fixtures'
import { AppRunsDetails } from './app-runs'
import {
  annotationCounts,
  apps,
  documentCounts,
  latestStorage,
  members,
  totalCount,
} from './fixtures'
import { AppDetails, CountDetails, MemberDetails } from './resource-details'
import { StorageDetails } from './storage'

// Keep the sample totals and breakdowns together inside the labeled drawer.
const plan = ALL_PLANS.professional
const samples = {
  teamMembers: {
    quota: { usage: members.length, limit: plan.teamMembers },
    details: <MemberDetails />,
  },
  buildApps: {
    quota: { usage: apps.length, limit: plan.buildApps },
    details: <AppDetails />,
  },
  appRuns: {
    quota: { usage: 18239, limit: plan.appRuns },
    details: <AppRunsDetails />,
  },
  knowledgeDocuments: {
    quota: { usage: totalCount(documentCounts), limit: plan.documents },
    details: <CountDetails kind="documents" />,
  },
  vectorSpace: {
    quota: { usage: latestStorage.mb, limit: 5120 },
    details: <StorageDetails />,
  },
  annotationQuota: {
    quota: { usage: totalCount(annotationCounts), limit: 2000 },
    details: <CountDetails kind="annotations" />,
  },
  triggerEvents: { quota: triggerQuota, details: <TriggerDetails /> },
}

export type UsageKind = keyof typeof samples

function Summary({ name, quota, unit }: { name: string; quota: BillingQuota; unit?: string }) {
  const { t } = useTranslation(['billing', 'appLog', 'datasetDocuments'])
  const { usage, limit, resetInDays } = quota
  if (limit === 'unlimited') {
    return (
      <section className="rounded-xl border-[0.5px] border-components-panel-border bg-background-section px-4 py-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-baseline gap-2 tabular-nums">
            <span className="title-4xl-semi-bold tracking-tight text-text-primary">
              {formatCount(usage)}
            </span>
            <span className="system-xs-medium text-text-tertiary">
              {t(($) => $['filter.period.monthToDate'], { ns: 'appLog' })}
            </span>
          </div>
          <Badge tone="accent" size="sm">
            {t(($) => $['pricing.runs.unlimited'], { ns: 'billing' })}
          </Badge>
        </div>
        <p className="mt-3 border-t border-divider-subtle pt-2.5 system-xs-regular text-text-tertiary">
          {t(($) => $['usagePage.appRunsTooltip'], { ns: 'billing' })}
        </p>
      </section>
    )
  }
  const ratio = usage / limit
  const meterTone = ratio >= 1 ? 'error' : ratio >= 0.8 ? 'warning' : 'neutral'
  const unitSuffix = unit ? ` ${unit}` : ''
  return (
    <section className="rounded-xl border-[0.5px] border-components-panel-border bg-background-section px-4 py-3.5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
        <div className="flex items-baseline gap-1.5 tabular-nums">
          <span className="title-4xl-semi-bold tracking-tight text-text-primary">
            {formatCount(usage)}
          </span>
          <span className="system-md-medium text-text-tertiary">
            / {formatCount(limit)}
            {unitSuffix}
          </span>
        </div>
        <span className="inline-flex items-center rounded-md bg-state-accent-hover px-2 py-0.5 system-xs-semibold text-text-accent tabular-nums">
          {(ratio * 100).toFixed(1)}%
        </span>
      </div>
      <Meter aria-label={name} value={usage} max={limit}>
        <MeterTrack className="h-2 rounded-full">
          <MeterIndicator tone={meterTone} className="rounded-full" />
        </MeterTrack>
      </Meter>
      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 system-xs-regular text-text-tertiary tabular-nums">
        <span className="inline-flex items-center gap-1.5">
          <span>{t(($) => $['list.status.available'], { ns: 'datasetDocuments' })}</span>
          <span className="system-xs-semibold text-text-primary">
            {formatCount(limit - usage)}
            {unitSuffix}
          </span>
        </span>
        {resetInDays !== undefined && (
          <span className="inline-flex items-center gap-1">
            <span aria-hidden className="i-ri-time-line size-3.5 text-text-quaternary" />
            {t(($) => $['usagePage.resetsIn'], { ns: 'billing', count: resetInDays })}
          </span>
        )}
      </div>
    </section>
  )
}

export default function UsageDemo({ kind, name }: { kind: UsageKind; name: string }) {
  const { quota, details } = samples[kind]
  return (
    <>
      <Summary name={name} quota={quota} unit={kind === 'vectorSpace' ? 'MB' : undefined} />
      {details}
    </>
  )
}
