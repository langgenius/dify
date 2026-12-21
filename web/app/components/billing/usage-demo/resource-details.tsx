import type { Mode, Resource } from './fixtures'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SearchInput } from '@/app/components/base/search-input'
import { formatCount } from '../trigger-usage-demo/fixtures'
import {
  annotationCounts,
  apps,
  documentCounts,
  members,
  modeBadgeColors,
  modeColors,
  modes,
  totalCount,
} from './fixtures'
import { ResourceName, UsageShare } from './usage-row'

const header =
  'grid min-h-8 items-center gap-2 rounded-lg bg-background-section-burn px-2.5 py-1.5 system-2xs-medium-uppercase tracking-wide text-text-tertiary'
const rowWrapper = 'border-b border-divider-subtle py-0.5 last:border-b-0'
const row =
  'grid min-h-12 items-center gap-2 rounded-lg px-2.5 py-2 system-xs-regular text-text-secondary tabular-nums transition-colors hover:bg-state-base-hover/60'
const listColumns = 'grid-cols-[minmax(0,1fr)_auto] sm:grid-cols-[minmax(0,1fr)_8rem_7.5rem]'

function ModeTag({ mode, label }: { mode: Mode; label: string }) {
  return (
    <span
      className={cn(
        'inline-flex w-fit items-center gap-1.5 rounded-md px-2 py-0.5 system-xs-medium whitespace-nowrap',
        modeBadgeColors[mode],
      )}
    >
      <span aria-hidden className={cn('size-1.5 shrink-0 rounded-full', modeColors[mode])} />
      {label}
    </span>
  )
}

function ListTitle({
  title,
  count,
  query,
  onChange,
}: {
  title: string
  count: number
  query: string
  onChange: (query: string) => void
}) {
  return (
    <div className="flex items-center justify-between gap-2">
      <h3 className="flex items-center gap-2 system-sm-semibold text-text-primary">
        {title}
        <Badge>{formatCount(count)}</Badge>
      </h3>
      <SearchInput className="w-40 max-w-1/2 sm:w-52" value={query} onValueChange={onChange} />
    </div>
  )
}

function NoMatches() {
  const { t } = useTranslation(['appLog'])
  return (
    <p
      role="status"
      className="flex flex-col items-center gap-2 py-12 system-sm-regular text-text-tertiary"
    >
      <span aria-hidden className="i-ri-search-line size-6 text-text-empty-state-icon" />
      {t(($) => $['export.noMatches'], { ns: 'appLog' })}
    </p>
  )
}

export function MemberDetails() {
  const { t } = useTranslation(['workspaceMembers', 'accountSettings', 'billing'])
  const [query, setQuery] = useState('')
  const filtered = members.filter(({ name, email }) =>
    `${name} ${email}`.toLowerCase().includes(query.trim().toLowerCase()),
  )
  return (
    <div className="space-y-3 pb-5">
      <ListTitle
        title={t(($) => $['usagePage.teamMembers'], { ns: 'billing' })}
        count={filtered.length}
        query={query}
        onChange={setQuery}
      />
      <div>
        <div className={cn(header, listColumns)}>
          <span>{t(($) => $['members.name'], { ns: 'workspaceMembers' })}</span>
          <span>{t(($) => $['members.role'], { ns: 'workspaceMembers' })}</span>
          <span className="hidden text-end sm:block">
            {t(($) => $['members.lastActive'], { ns: 'workspaceMembers' })}
          </span>
        </div>
        <div className="mt-1">
          {filtered.map(({ name, email, role, active }) => (
            <div key={email} className={rowWrapper}>
              <div className={cn(row, listColumns, 'py-2.5')}>
                <div className="flex min-w-0 items-center gap-2.5">
                  <span
                    aria-hidden
                    className={cn(
                      'flex size-8 shrink-0 items-center justify-center rounded-full system-sm-semibold ring-1 ring-effects-icon-border ring-inset',
                      role === 'roleOwner'
                        ? 'bg-util-colors-blue-blue-50 text-util-colors-blue-blue-600'
                        : 'bg-util-colors-teal-teal-50 text-util-colors-teal-teal-600',
                    )}
                  >
                    {name[0]}
                  </span>
                  <span className="min-w-0 wrap-anywhere">
                    <span className="block system-sm-medium text-text-primary">{name}</span>
                    <span className="block system-xs-regular text-text-tertiary">{email}</span>
                    <span className="mt-1 inline-flex items-center gap-1 system-2xs-regular text-text-tertiary sm:hidden">
                      <span aria-hidden className="i-ri-time-line size-3 text-text-quaternary" />
                      {t(($) => $['members.lastActive'], { ns: 'workspaceMembers' })} · {active}
                    </span>
                  </span>
                </div>
                <Badge
                  tone={role === 'roleOwner' ? 'accent' : 'neutral'}
                  className="justify-self-start"
                >
                  {t(($) => $[`personalAccessToken.${role}`], { ns: 'accountSettings' })}
                </Badge>
                <span className="hidden text-end whitespace-nowrap sm:block">{active}</span>
              </div>
            </div>
          ))}
        </div>
        {!filtered.length && <NoMatches />}
      </div>
    </div>
  )
}

function matches(resource: Resource, query: string) {
  return `${resource.name} ${resource.zh}`.toLowerCase().includes(query.trim().toLowerCase())
}

export function AppDetails() {
  const { t } = useTranslation(['app', 'appLog'])
  const [query, setQuery] = useState('')
  const [mode, setMode] = useState<Mode | 'all'>('all')
  const searched = apps.filter((app) => matches(app, query))
  const filtered = searched.filter((app) => mode === 'all' || app.mode === mode)
  return (
    <div className="space-y-3 pb-5">
      <div className="space-y-2.5">
        <ListTitle
          title={t(($) => $['appSelector.label'], { ns: 'app' })}
          count={filtered.length}
          query={query}
          onChange={setQuery}
        />
        <div className="flex flex-wrap gap-1.5">
          {(['all', ...modes] as const).map((kind) => (
            <button
              key={kind}
              type="button"
              aria-pressed={kind === mode}
              onClick={() => setMode(kind)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-divider-subtle bg-background-section/60 px-2.5 py-1 system-xs-medium text-text-secondary outline-state-accent-solid transition-colors hover:border-divider-regular hover:bg-state-base-hover focus-visible:outline-2 aria-pressed:border-components-actionbar-border-accent aria-pressed:bg-state-accent-hover aria-pressed:text-text-accent aria-pressed:shadow-2xs"
            >
              {kind !== 'all' && (
                <span
                  aria-hidden
                  className={cn('size-1.5 shrink-0 rounded-full', modeColors[kind])}
                />
              )}
              <span>{t(($) => $[`types.${kind}`], { ns: 'app' })}</span>
              <span className="tabular-nums opacity-70">
                {kind === 'all'
                  ? searched.length
                  : searched.filter((app) => app.mode === kind).length}
              </span>
            </button>
          ))}
        </div>
      </div>
      <div>
        <div className={cn(header, listColumns)}>
          <span>{t(($) => $['newApp.name'], { ns: 'app' })}</span>
          <span className="hidden sm:block">
            {t(($) => $['studio.filters.types'], { ns: 'app' })}
          </span>
          <span className="text-end">
            {t(($) => $['table.header.updatedTime'], { ns: 'appLog' })}
          </span>
        </div>
        <div className="mt-1">
          {filtered.map((app) => {
            const label = t(($) => $[`types.${app.mode}`], { ns: 'app' })
            return (
              <div key={app.name} className={rowWrapper}>
                <div className={cn(row, listColumns)}>
                  <ResourceName
                    resource={app}
                    subtitle={
                      <span className="mt-0.5 inline-flex items-center gap-1 system-2xs-regular text-text-tertiary sm:hidden">
                        <span
                          aria-hidden
                          className={cn('size-1.5 shrink-0 rounded-full', modeColors[app.mode])}
                        />
                        {label}
                      </span>
                    }
                  />
                  <span className="hidden sm:block">
                    <ModeTag mode={app.mode} label={label} />
                  </span>
                  <span className="text-end whitespace-nowrap">{app.updated}</span>
                </div>
              </div>
            )
          })}
        </div>
        {!filtered.length && <NoMatches />}
      </div>
    </div>
  )
}

export function CountDetails({ kind }: { kind: 'documents' | 'annotations' }) {
  const { t } = useTranslation(['app', 'billing', 'appAnnotation', 'datasetDocuments'])
  const [query, setQuery] = useState('')
  const documents = kind === 'documents'
  const title = documents
    ? t(($) => $['hitHistoryTable.source'], { ns: 'appAnnotation' })
    : t(($) => $['appSelector.label'], { ns: 'app' })
  const rows = documents ? documentCounts : annotationCounts
  const total = totalCount(rows)
  const filtered = rows.filter((item) => matches(item, query))
  const columns = 'grid-cols-[minmax(0,1fr)_5.25rem_4.5rem] sm:grid-cols-[minmax(0,1fr)_32%_7.5rem]'
  return (
    <div className="space-y-3 pb-5">
      <ListTitle title={title} count={filtered.length} query={query} onChange={setQuery} />
      <div>
        <div className={cn(header, columns)}>
          <span>{title}</span>
          <span className="text-end">%</span>
          <span className="text-end">
            {documents
              ? t(($) => $['list.title'], { ns: 'datasetDocuments' })
              : t(($) => $['usagePage.annotationQuota'], { ns: 'billing' })}
          </span>
        </div>
        <div className="mt-1">
          {filtered.map((item) => {
            const barColor =
              'mode' in item
                ? modeColors[item.mode]
                : 'workspaceTotal' in item && item.workspaceTotal
                  ? 'bg-util-colors-indigo-indigo-500'
                  : 'bg-util-colors-teal-teal-500'
            return (
              <div key={item.name} className={rowWrapper}>
                <div className={cn(row, columns)}>
                  <ResourceName
                    resource={item}
                    subtitle={
                      'workspaceTotal' in item &&
                      item.workspaceTotal && (
                        <span className="mt-0.5 block system-2xs-regular text-text-tertiary">
                          {t(($) => $['usagePage.workspaceTotal'], { ns: 'billing' })}
                        </span>
                      )
                    }
                  />
                  <UsageShare count={item.count} total={total} color={barColor} />
                  <span className="text-end system-sm-semibold text-text-primary">
                    {formatCount(item.count)}
                  </span>
                </div>
              </div>
            )
          })}
        </div>
        {!filtered.length && <NoMatches />}
      </div>
    </div>
  )
}
