'use client'

import type { KnowledgeFsOverviewActivityResponse } from '@dify/contracts/api/console/knowledge-fs/types.gen'
import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { DrawerProps } from '@langgenius/dify-ui/drawer'
import type { ActivityDateRange, ActivityOperator, ActivityRange } from './overview-activity-types'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Drawer,
  DrawerBackdrop,
  DrawerClose,
  DrawerContent,
  DrawerPopup,
  DrawerPortal,
  DrawerTitle,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import dayjs from 'dayjs'
import { useAtomValue, useAtomValueRawSync, useSetAtom } from 'jotai'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  DatePicker,
  DatePickerContent,
  DatePickerLabel,
  DatePickerTrigger,
  DatePickerValue,
} from '@/app/components/base/date-time-picker/date-picker'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { consoleQuery } from '@/service/console'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import { getAvatarInitial } from '@/utils/avatar'
import { activityDatesForRange } from './overview-activity-types'
import { EmptyInline, Panel, Skeleton } from './overview-panel'
import {
  overviewActivityPreviewDataAtom,
  overviewActivityPreviewErrorAtom,
  overviewActivityPreviewPendingAtom,
  overviewActivityPreviewRefetchingAtom,
  overviewKnowledgeSpaceIdAtom,
  overviewShowEmptyModulesAtom,
  overviewShowIndexingAtom,
  retryOverviewActivityPreviewAtom,
} from './state'

const ACTIVITY_RANGES: ActivityRange[] = ['today', '7d', '30d', '90d', 'all', 'custom']
const ACTIVITY_PAGE_SIZE = 20

function activityOperationLabel(
  activity: KnowledgeFsOverviewActivityResponse,
  t: ReturnType<
    typeof useTranslation<['knowledgeSpace', 'knowledgeOverview', 'knowledgeTasks']>
  >['t'],
) {
  if (activity.action.startsWith('source.'))
    return t(($) => $['overview.operation.source_sync'], { ns: 'knowledgeTasks' })
  if (activity.action.startsWith('document.'))
    return t(($) => $['overview.operation.document_processing'], { ns: 'knowledgeTasks' })
  if (activity.action.startsWith('query.'))
    return t(($) => $['overview.queryOutcomes'], { ns: 'knowledgeOverview' })
  if (activity.action === 'permission.updated') return t(($) => $.permission)
  if (activity.action === 'settings.updated')
    return t(($) => $['overview.updateEvidence'], { ns: 'knowledgeOverview' })
  return t(($) => $.backgroundTasks)
}

function activityLabel(
  activity: KnowledgeFsOverviewActivityResponse,
  t: ReturnType<
    typeof useTranslation<['knowledgeSpace', 'knowledgeOverview', 'knowledgeTasks']>
  >['t'],
) {
  if (activity.action === 'query.requested') {
    const question = activity.details.question
    const mode = activity.details.mode
    const label =
      typeof question === 'string' && question.trim()
        ? `${t(($) => $['qualityPage.question'])}: ${question}`
        : activityOperationLabel(activity, t)
    return typeof mode === 'string' && mode.trim() ? `${label} — ${mode}` : label
  }

  const operation = activityOperationLabel(activity, t)
  let label: string
  if (activity.result === 'success')
    label = t(($) => $['overview.activityCompleted'], { ns: 'knowledgeOverview', operation })
  else if (activity.result === 'failure')
    label = t(($) => $['overview.activityFailed'], { ns: 'knowledgeOverview', operation })
  else if (activity.result === 'canceled')
    label = t(($) => $['overview.activityCanceled'], { ns: 'knowledgeOverview', operation })
  else label = t(($) => $['overview.activityRunning'], { ns: 'knowledgeOverview', operation })

  const detail = [
    activity.details.reasonCode,
    activity.details.statusCode,
    activity.details.providerId,
    activity.details.mode,
  ].find((value): value is string => typeof value === 'string' && Boolean(value.trim()))
  if (!detail) return label

  const readableDetail = /^[A-Z0-9_]+$/.test(detail)
    ? detail
        .toLocaleLowerCase()
        .replaceAll('_', ' ')
        .replace(/^./, (character) => character.toLocaleUpperCase())
    : detail
  return `${label} — ${readableDetail}`
}

function compactIdentifier(value: string) {
  const normalized = value.replace(/^dify-account:/, '')
  return normalized.length > 16 ? `${normalized.slice(0, 8)}…${normalized.slice(-4)}` : normalized
}

function activityActor(
  activity: KnowledgeFsOverviewActivityResponse,
  members: AccountWithRoleResponse[],
  systemLabel: string,
) {
  if (activity.actor.type === 'system') return { avatar: null, name: systemLabel, system: true }

  const accountId = activity.actor.id?.replace(/^dify-account:/, '')
  const member = members.find((candidate) => candidate.id === accountId)
  return {
    avatar: member?.avatar_url ?? null,
    name: member?.name || compactIdentifier(activity.actor.id || systemLabel),
    system: false,
  }
}

function ActivityActor({
  activity,
  members,
  showName = true,
  size = 'xxs',
}: {
  activity: KnowledgeFsOverviewActivityResponse
  members: AccountWithRoleResponse[]
  showName?: boolean
  size?: 'xxs' | 'xs'
}) {
  const { t } = useTranslation(['knowledgeOverview'])
  const actor = activityActor(
    activity,
    members,
    t(($) => $['overview.system'], { ns: 'knowledgeOverview' }),
  )

  return (
    <>
      {actor.system ? (
        <span className="system-2xs-semibold flex size-5 shrink-0 items-center justify-center rounded-full bg-util-colors-gray-gray-300 text-text-secondary">
          S
        </span>
      ) : (
        <Avatar size={size} aria-hidden={showName || undefined} title={actor.name}>
          <AvatarFallback>{getAvatarInitial(actor.name)}</AvatarFallback>
          <AvatarImage src={actor.avatar || undefined} alt={showName ? '' : actor.name} />
        </Avatar>
      )}
      {showName && <span className="truncate text-text-secondary">{actor.name}</span>}
    </>
  )
}

function RecentActivity({ onOpenAll }: { onOpenAll: () => void }) {
  const { t, i18n } = useTranslation(['knowledgeSpace', 'knowledgeOverview', 'knowledgeTasks'])
  const { t: tCommon } = useTranslation(['common'])
  const activities = useAtomValueRawSync(overviewActivityPreviewDataAtom)
  const empty = useAtomValueRawSync(overviewShowEmptyModulesAtom)
  const error = useAtomValueRawSync(overviewActivityPreviewErrorAtom)
  const indexing = useAtomValueRawSync(overviewShowIndexingAtom)
  const loading = useAtomValueRawSync(overviewActivityPreviewPendingAtom)
  const retrying = useAtomValueRawSync(overviewActivityPreviewRefetchingAtom)
  const retry = useSetAtom(retryOverviewActivityPreviewAtom)
  const members =
    useQuery(consoleQuery.workspaces.current.members.get.queryOptions({ input: {} })).data
      ?.accounts ?? []
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 60_000)
    return () => window.clearInterval(timer)
  }, [])
  const formatWhen = (value: string) => {
    const timestamp = new Date(value)
    const elapsedMinutes = Math.max(0, Math.floor((now - timestamp.getTime()) / 60_000))
    const relativeTime = new Intl.RelativeTimeFormat(i18n.language, { numeric: 'auto' })
    if (elapsedMinutes < 60) return relativeTime.format(-elapsedMinutes, 'minute')
    const elapsedHours = Math.floor(elapsedMinutes / 60)
    if (elapsedHours < 24) return relativeTime.format(-elapsedHours, 'hour')
    const elapsedDays = Math.floor(elapsedHours / 24)
    if (elapsedDays < 7) return relativeTime.format(-elapsedDays, 'day')
    return new Intl.DateTimeFormat(i18n.language, { day: 'numeric', month: 'short' }).format(
      timestamp,
    )
  }

  if (error)
    return (
      <section className="flex min-w-0 flex-col gap-2 pt-6">
        <h2 className="system-md-medium text-text-secondary">
          {t(($) => $['overview.recentActivity'], { ns: 'knowledgeOverview' })}
        </h2>
        <Panel className="flex h-50 border border-components-panel-border p-4 shadow-none">
          <div
            role="alert"
            className="flex min-h-0 flex-1 flex-col items-center justify-center text-center"
          >
            <span aria-hidden className="i-ri-error-warning-line size-6 text-text-tertiary" />
            <p className="mt-3 body-sm-regular text-text-tertiary">
              {t(($) => $.tasksErrorDescription)}
            </p>
            <Button
              className="mt-4"
              loading={retrying}
              size="sm"
              variant="secondary"
              onClick={retry}
            >
              {tCommon(($) => $['operation.retry'])}
            </Button>
          </div>
        </Panel>
      </section>
    )

  if (empty)
    return (
      <section className={cn('flex min-w-0 flex-col gap-2 pt-6', indexing ? 'h-67.75' : 'h-63')}>
        <h2 className="text-[15px] leading-6 font-medium text-text-secondary">
          {t(($) => $['overview.recentActivity'], { ns: 'knowledgeOverview' })}
        </h2>
        <Panel
          className={cn(
            'flex border border-components-panel-border p-4 shadow-none',
            indexing ? 'h-53.75' : 'h-50',
          )}
        >
          <EmptyInline
            icon="i-ri-time-line"
            title={
              indexing
                ? t(($) => $['overview.syncInProgress'], { ns: 'knowledgeOverview' })
                : t(($) => $['overview.noActivity'], { ns: 'knowledgeOverview' })
            }
            description={
              indexing
                ? t(($) => $['overview.syncInProgressDescription'], { ns: 'knowledgeOverview' })
                : t(($) => $['overview.noActivityDescription'], { ns: 'knowledgeOverview' })
            }
          />
        </Panel>
      </section>
    )

  return (
    <section className="flex min-w-0 flex-col gap-2 pt-6">
      <header className="flex h-6 items-center justify-between">
        <h2 className="text-[15px] leading-6 font-medium text-text-secondary">
          {t(($) => $['overview.recentActivity'], { ns: 'knowledgeOverview' })}
        </h2>
        <Button size="sm" variant="ghost-accent" onClick={onOpenAll}>
          {t(($) => $['overview.allActivity'], { ns: 'knowledgeOverview' })}
        </Button>
      </header>
      <Panel className="flex max-h-76.25 flex-col overflow-hidden border border-divider-subtle px-4 pt-4 pb-3 shadow-none">
        {loading || activities.length ? (
          <div
            role="table"
            aria-label={t(($) => $['overview.recentActivity'], { ns: 'knowledgeOverview' })}
            className="min-h-0 min-w-151 overflow-x-hidden overflow-y-auto overscroll-contain"
          >
            <div
              role="row"
              className="grid grid-cols-[100px_minmax(280px,1fr)_200px] items-center gap-3 pb-2 system-2xs-medium-uppercase text-text-tertiary"
            >
              <span role="columnheader" className="relative">
                <span className="sr-only">
                  {t(($) => $['overview.when'], { ns: 'knowledgeOverview' })}
                </span>
              </span>
              <span role="columnheader">
                {t(($) => $['overview.activity'], { ns: 'knowledgeOverview' })}
              </span>
              <span role="columnheader">
                {t(($) => $['overview.operator'], { ns: 'knowledgeOverview' })}
              </span>
            </div>
            <div className="h-px bg-divider-subtle" />
            {loading
              ? [
                  ['activity-1', 55],
                  ['activity-2', 55],
                  ['activity-3', 55],
                  ['activity-4', 55],
                  ['activity-5', 41],
                ].map(([key, width]) => (
                  <div key={key} role="row" className="flex h-9 items-center py-2">
                    <Skeleton className="h-3.5" style={{ width: `${width}%` }} />
                  </div>
                ))
              : activities.map((activity) => (
                  <div
                    key={activity.id}
                    role="row"
                    className="-mx-3 grid h-9 grid-cols-[100px_minmax(280px,1fr)_200px] items-center gap-3 rounded-lg px-3 system-xs-regular transition-colors hover:bg-state-base-hover motion-reduce:transition-none"
                  >
                    <span role="cell" className="whitespace-nowrap text-text-tertiary">
                      {formatWhen(activity.occurred_at)}
                    </span>
                    <span role="cell" className="min-w-0 truncate text-text-secondary">
                      {activityLabel(activity, t)}
                    </span>
                    <span role="cell" className="flex min-w-0 items-center gap-2">
                      <ActivityActor activity={activity} members={members} />
                    </span>
                  </div>
                ))}
          </div>
        ) : (
          <EmptyInline
            icon="i-ri-history-line"
            title={t(($) => $['overview.noActivity'], { ns: 'knowledgeOverview' })}
            description={t(($) => $['overview.noActivityDescription'], { ns: 'knowledgeOverview' })}
          />
        )}
      </Panel>
    </section>
  )
}

export function OverviewActivity() {
  const [drawerOpen, setDrawerOpen] = useState(false)

  return (
    <>
      <div className="mt-3">
        <RecentActivity onOpenAll={() => setDrawerOpen(true)} />
      </div>
      <ActivityDrawer open={drawerOpen} onOpenChange={setDrawerOpen} />
    </>
  )
}

function ActivityDateRangePicker({
  dates,
  minDate,
  onChange,
}: {
  dates: ActivityDateRange
  minDate?: ActivityDateRange['start']
  onChange: (dates: ActivityDateRange) => void
}) {
  const { t, i18n } = useTranslation(['knowledgeOverview'])
  const today = dayjs().format('YYYY-MM-DD')
  const formatter = useMemo(
    () => new Intl.DateTimeFormat(i18n.language, { day: 'numeric', month: 'short' }),
    [i18n.language],
  )
  const timeRangeLabel = t(($) => $['overview.timeRange'], { ns: 'knowledgeOverview' })
  const start = dates.start.format('YYYY-MM-DD')
  const end = dates.end.format('YYYY-MM-DD')
  const minDay = minDate?.format('YYYY-MM-DD')
  const triggerClassName =
    'h-5 w-auto min-w-0 flex-1 truncate rounded px-1 system-xs-regular text-components-input-text-filled'

  return (
    <div
      role="group"
      aria-label={timeRangeLabel}
      className="flex h-6 w-35 shrink-0 items-center rounded-lg bg-background-section px-1"
    >
      <DatePicker
        value={start}
        minDate={minDay}
        maxDate={[end, today].sort()[0]}
        onValueChange={(next) => {
          if (next) onChange({ end: dates.end, start: dayjs(next).startOf('day') })
        }}
      >
        <DatePickerLabel className="sr-only">{`${timeRangeLabel} start`}</DatePickerLabel>
        <DatePickerTrigger className={triggerClassName}>
          <DatePickerValue>{formatter.format(dates.start.toDate())}</DatePickerValue>
        </DatePickerTrigger>
        <DatePickerContent />
      </DatePicker>
      <span aria-hidden className="text-text-quaternary">
        –
      </span>
      <DatePicker
        value={end}
        minDate={minDay && minDay > start ? minDay : start}
        maxDate={today}
        onValueChange={(next) => {
          if (next) onChange({ end: dayjs(next).endOf('day'), start: dates.start })
        }}
      >
        <DatePickerLabel className="sr-only">{`${timeRangeLabel} end`}</DatePickerLabel>
        <DatePickerTrigger className={triggerClassName}>
          <DatePickerValue>{formatter.format(dates.end.toDate())}</DatePickerValue>
        </DatePickerTrigger>
        <DatePickerContent />
      </DatePicker>
    </div>
  )
}

function ActivityDrawer({
  onOpenChange,
  open,
}: Required<Pick<DrawerProps, 'open' | 'onOpenChange'>>) {
  const { t, i18n } = useTranslation(['knowledgeSpace', 'knowledgeOverview', 'knowledgeTasks'])
  const { t: tCommon } = useTranslation(['common'])
  const { t: tActivityLog } = useTranslation(['appLog'])
  const isCloudEdition = useAtomValue(deploymentEditionAtom) === 'CLOUD'
  const knowledgeSpaceId = useAtomValueRawSync(overviewKnowledgeSpaceIdAtom)
  const members =
    useQuery(consoleQuery.workspaces.current.members.get.queryOptions({ input: {} })).data
      ?.accounts ?? []
  const [range, setRange] = useState<ActivityRange>('today')
  const [dates, setDates] = useState<ActivityDateRange>(() => activityDatesForRange('today'))
  const [operator, setOperator] = useState<ActivityOperator>('all')
  const minDate = isCloudEdition ? activityDatesForRange('90d').start : undefined
  const activityStart = minDate && dates.start.isBefore(minDate) ? minDate : dates.start
  const activityEnd = minDate && dates.end.isBefore(minDate) ? minDate.endOf('day') : dates.end
  const activityFrom = range === 'all' && !isCloudEdition ? undefined : activityStart.toISOString()
  const activityTo = range === 'all' && !isCloudEdition ? undefined : activityEnd.toISOString()
  const activityRanges = isCloudEdition
    ? ACTIVITY_RANGES.filter((value) => value !== 'all')
    : ACTIVITY_RANGES
  const activityActorType =
    operator === 'all' ? undefined : operator === 'system' ? 'system' : 'member'
  const activityActorId = operator.startsWith('member:')
    ? `dify-account:${operator.slice(7)}`
    : undefined
  const activityQuery = useInfiniteQuery(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.overview.activity.get.infiniteOptions({
      enabled: open,
      getNextPageParam: (lastPage) => lastPage.next_cursor,
      initialPageParam: null as string | null,
      placeholderData: keepPreviousDataForKey(
        consoleQuery.knowledgeFs.spaces.byControlSpaceId.overview.activity.get.key({
          input: { params: { control_space_id: knowledgeSpaceId } },
          type: 'infinite',
        }),
      ),
      input: (pageParam) => ({
        params: { control_space_id: knowledgeSpaceId },
        query: {
          ...(activityActorId ? { actor_id: activityActorId } : {}),
          ...(activityActorType ? { actor_type: activityActorType } : {}),
          ...(typeof pageParam === 'string' ? { cursor: pageParam } : {}),
          ...(activityFrom ? { from_at: activityFrom } : {}),
          limit: ACTIVITY_PAGE_SIZE,
          ...(activityTo ? { to_at: activityTo } : {}),
        },
      }),
    }),
  )
  const activities = activityQuery.data?.pages.flatMap((page) => page.data) ?? []
  // Background refreshes, including task-completion invalidation, keep the loaded rows visible.
  const loading = activityQuery.isPending || (activityQuery.isPlaceholderData && !activities.length)
  const retryButton = (
    <Button
      loading={activityQuery.isRefetching}
      size="sm"
      variant="secondary"
      onClick={() => void activityQuery.refetch()}
    >
      {tCommon(($) => $['operation.retry'])}
    </Button>
  )
  const rangeTriggerRef = useRef<HTMLButtonElement>(null)
  const restoreFilterFocusRef = useRef(false)
  const now = dayjs()
  const dateFormatter = useMemo(
    () =>
      new Intl.DateTimeFormat(i18n.language, {
        day: 'numeric',
        month: 'short',
        weekday: 'short',
      }),
    [i18n.language],
  )
  const timeFormatter = useMemo(
    () => new Intl.DateTimeFormat(i18n.language, { hour: 'numeric', minute: '2-digit' }),
    [i18n.language],
  )
  const relativeTimeFormatter = useMemo(
    () => new Intl.RelativeTimeFormat(i18n.language, { numeric: 'auto', style: 'narrow' }),
    [i18n.language],
  )
  const groups = activities.reduce<Record<string, KnowledgeFsOverviewActivityResponse[]>>(
    (result, task) => {
      const key = dayjs(task.occurred_at).format('YYYY-MM-DD')
      result[key] ??= []
      result[key].push(task)
      return result
    },
    {},
  )
  const groupLabel = (key: string) => {
    const date = dayjs(key)
    if (date.isSame(now, 'day')) return t(($) => $['overview.today'], { ns: 'knowledgeOverview' })
    if (date.isSame(now.subtract(1, 'day'), 'day'))
      return t(($) => $['overview.yesterday'], { ns: 'knowledgeOverview' })
    return dateFormatter.format(date.toDate())
  }
  const activityTime = (occurredAt: string) => {
    const occurred = dayjs(occurredAt)
    if (!occurred.isSame(now, 'day')) return timeFormatter.format(occurred.toDate())
    const elapsedMinutes = Math.max(0, now.diff(occurred, 'minute'))
    if (elapsedMinutes < 60) return relativeTimeFormatter.format(-elapsedMinutes, 'minute')
    return relativeTimeFormatter.format(-Math.floor(elapsedMinutes / 60), 'hour')
  }
  const rangeLabel: Record<ActivityRange, string> = {
    '30d': t(($) => $['overview.last30Days'], { ns: 'knowledgeOverview' }),
    '7d': t(($) => $['overview.last7Days'], { ns: 'knowledgeOverview' }),
    '90d': t(($) => $['overview.last90Days'], { ns: 'knowledgeOverview' }),
    all: t(($) => $['overview.allTime'], { ns: 'knowledgeOverview' }),
    custom: tActivityLog(($) => $['filter.period.custom']),
    today: t(($) => $['overview.today'], { ns: 'knowledgeOverview' }),
  }
  const rangeTriggerLabel: Record<ActivityRange, string> = {
    ...rangeLabel,
    '30d': t(($) => $['overview.thirtyDays'], { ns: 'knowledgeOverview' }),
    '7d': t(($) => $['overview.sevenDays'], { ns: 'knowledgeOverview' }),
    '90d': t(($) => $['overview.ninetyDays'], { ns: 'knowledgeOverview' }),
  }
  const operatorLabel =
    operator === 'all'
      ? tActivityLog(($) => $['filter.annotation.all'])
      : operator === 'system'
        ? t(($) => $['overview.system'], { ns: 'knowledgeOverview' })
        : members.find((member) => `member:${member.id}` === operator)?.name || operator.slice(7)
  const clearFilters = () => {
    restoreFilterFocusRef.current = true
    setRange('today')
    setDates(activityDatesForRange('today'))
    setOperator('all')
  }

  const handleRangeChange = (nextRange: ActivityRange) => {
    setRange(nextRange)
    if (nextRange !== 'custom') setDates(activityDatesForRange(nextRange))
  }

  const handleDatesChange = (nextDates: ActivityDateRange) => {
    setDates(nextDates)
    setRange('custom')
  }

  useEffect(() => {
    if (!restoreFilterFocusRef.current) return
    restoreFilterFocusRef.current = false
    rangeTriggerRef.current?.focus({ preventScroll: true })
  }, [range])

  return (
    <Drawer open={open} swipeDirection="right" onOpenChange={onOpenChange}>
      <DrawerPortal>
        <DrawerBackdrop className="bg-transparent" />
        <DrawerViewport>
          <DrawerPopup className="data-[swipe-direction=right]:w-120 data-[swipe-direction=right]:max-w-[calc(100vw-1rem)]">
            <DrawerContent className="bg-components-panel-bg">
              <header className="flex h-16 shrink-0 items-center px-5">
                <div className="flex w-full items-center justify-between gap-3">
                  <DrawerTitle className="system-lg-semibold text-text-primary">
                    {t(($) => $['overview.allActivity'], { ns: 'knowledgeOverview' })}
                  </DrawerTitle>
                  <DrawerClose
                    render={
                      <IconButton aria-label={tCommon(($) => $['operation.close'])} size="lg">
                        <span aria-hidden className="i-ri-close-line size-5" />
                      </IconButton>
                    }
                  />
                </div>
              </header>
              <div className="flex h-9 shrink-0 items-start gap-1 border-b border-divider-subtle px-5">
                <Select
                  value={range}
                  onValueChange={(value) => handleRangeChange(value as ActivityRange)}
                >
                  <SelectTrigger
                    ref={rangeTriggerRef}
                    aria-label={t(($) => $['overview.timeRange'], { ns: 'knowledgeOverview' })}
                    className="h-6 w-20 min-w-0 shrink-0 bg-background-section shadow-none"
                  >
                    <SelectValue>{rangeTriggerLabel[range]}</SelectValue>
                    <SelectIcon />
                  </SelectTrigger>
                  <SelectContent>
                    {activityRanges.map((value) => (
                      <SelectItem key={value} value={value}>
                        <SelectItemText>{rangeLabel[value]}</SelectItemText>
                        <SelectItemIndicator />
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                {range === 'all' ? (
                  <div className="flex h-6 w-35 shrink-0 items-center rounded-lg bg-background-section px-2 system-xs-regular text-text-tertiary">
                    {rangeLabel.all}
                  </div>
                ) : (
                  <ActivityDateRangePicker
                    dates={dates}
                    minDate={minDate}
                    onChange={handleDatesChange}
                  />
                )}
                <Select
                  value={operator}
                  onValueChange={(value) => setOperator(value as ActivityOperator)}
                >
                  <SelectTrigger
                    aria-label={t(($) => $['overview.operator'], { ns: 'knowledgeOverview' })}
                    className="h-6 w-50 min-w-0 shrink-0 bg-background-section shadow-none"
                  >
                    <SelectValue>{operatorLabel}</SelectValue>
                    <SelectIcon />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">
                      <SelectItemText>
                        {tActivityLog(($) => $['filter.annotation.all'])}
                      </SelectItemText>
                      <SelectItemIndicator />
                    </SelectItem>
                    <SelectItem value="system">
                      <SelectItemText>
                        {t(($) => $['overview.system'], { ns: 'knowledgeOverview' })}
                      </SelectItemText>
                      <SelectItemIndicator />
                    </SelectItem>
                    {members.map((member) => (
                      <SelectItem key={member.id} value={`member:${member.id}`}>
                        <SelectItemText>{member.name || member.email}</SelectItemText>
                        <SelectItemIndicator />
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="min-h-0 flex-1 overflow-y-auto">
                {loading ? (
                  <div className="px-5 pt-3">
                    <Skeleton className="ms-5 h-3 w-14" />
                    <div className="mt-2 space-y-0">
                      {[248, 300, 210, 280, 236, 264].map((width) => (
                        <div key={width} className="flex h-13.5 items-center px-5">
                          <Skeleton className="size-6 shrink-0 rounded-full" />
                          <div className="ms-3 min-w-0 flex-1">
                            <Skeleton className="h-3" style={{ width }} />
                            <Skeleton className="mt-1.5 h-2.5 w-37" />
                          </div>
                          <Skeleton className="h-2.5 w-10" />
                        </div>
                      ))}
                    </div>
                  </div>
                ) : activities.length ? (
                  <>
                    {activityQuery.isError && (
                      <div
                        role="alert"
                        className="mx-5 mt-3 flex items-center justify-between gap-3 rounded-lg bg-background-section px-3 py-2"
                      >
                        <p className="min-w-0 system-xs-regular text-text-tertiary">
                          {t(($) => $.tasksErrorDescription)}
                        </p>
                        {retryButton}
                      </div>
                    )}
                    <div
                      aria-busy={activityQuery.isPlaceholderData || undefined}
                      className={cn(
                        activityQuery.isPlaceholderData && 'opacity-60 transition-opacity',
                      )}
                    >
                      {Object.entries(groups).map(([key, group]) => (
                        <section key={key}>
                          <h3 className="sticky top-0 z-10 flex h-11 items-end bg-components-panel-bg px-5 pb-2 system-xs-regular text-text-tertiary">
                            {groupLabel(key)}
                          </h3>
                          <ul>
                            {group.map((activity) => (
                              <li
                                key={activity.id}
                                className="flex min-h-13.5 items-start gap-3 px-5 py-2.5"
                              >
                                <span className="flex size-6 shrink-0 items-center">
                                  <ActivityActor
                                    activity={activity}
                                    members={members}
                                    showName={false}
                                    size="xs"
                                  />
                                </span>
                                <div className="min-w-0 flex-1 leading-4">
                                  <p className="line-clamp-2 system-sm-regular text-text-secondary">
                                    {activityLabel(activity, t)}
                                  </p>
                                  <p className="system-xs-regular text-text-tertiary">
                                    {
                                      activityActor(
                                        activity,
                                        members,
                                        t(($) => $['overview.system'], { ns: 'knowledgeOverview' }),
                                      ).name
                                    }
                                  </p>
                                </div>
                                <time
                                  className="shrink-0 system-xs-regular text-text-tertiary"
                                  dateTime={activity.occurred_at}
                                >
                                  {activityTime(activity.occurred_at)}
                                </time>
                              </li>
                            ))}
                          </ul>
                        </section>
                      ))}
                    </div>
                    <div className="flex h-11 items-start justify-center pt-4">
                      {activityQuery.hasNextPage && (
                        <Button
                          loading={activityQuery.isFetchingNextPage}
                          size="sm"
                          variant="secondary"
                          onClick={() => void activityQuery.fetchNextPage()}
                        >
                          {t(($) => $['overview.loadMore'], { ns: 'knowledgeOverview' })}
                          <span aria-hidden className="ms-1 i-ri-arrow-down-s-line size-4" />
                        </Button>
                      )}
                    </div>
                  </>
                ) : activityQuery.isError ? (
                  <div
                    role="alert"
                    className="flex h-72.25 flex-col items-center justify-end pb-0 text-center"
                  >
                    <span
                      aria-hidden
                      className="i-ri-error-warning-line size-6 text-text-tertiary"
                    />
                    <p className="mt-3 body-sm-regular text-text-tertiary">
                      {t(($) => $.tasksErrorDescription)}
                    </p>
                    <div className="mt-4">{retryButton}</div>
                  </div>
                ) : (
                  <div className="flex h-72.25 flex-col items-center justify-end pb-0 text-center">
                    <span className="flex size-11 items-center justify-center rounded-xl bg-background-section text-text-tertiary">
                      <span aria-hidden className="i-ri-search-line size-5" />
                    </span>
                    <p className="mt-4 system-md-medium text-text-primary">
                      {t(($) => $['overview.noMatchingActivity'], { ns: 'knowledgeOverview' })}
                    </p>
                    <p className="mt-1 body-xs-regular text-text-tertiary">
                      {t(($) => $['overview.noMatchingActivityDescription'], {
                        ns: 'knowledgeOverview',
                      })}
                    </p>
                    <button
                      type="button"
                      className="mt-3 system-xs-medium text-text-accent outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                      onClick={clearFilters}
                    >
                      {tCommon(($) => $['operation.clear'])}
                    </button>
                  </div>
                )}
              </div>
            </DrawerContent>
          </DrawerPopup>
        </DrawerViewport>
      </DrawerPortal>
    </Drawer>
  )
}
