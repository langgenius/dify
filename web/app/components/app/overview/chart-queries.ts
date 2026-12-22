import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { QueryExecuteOptions, QueryKey } from '@tanstack/react-query'
import type { SelectorParam } from 'i18next'
import type { CHART_TYPE_CONFIG, ChartRow } from './app-chart-utils'
import { consoleQuery } from '@/service/console'

export type ChartPeriodQuery = {
  start: string
  end: string
}

export type ChartResponse = {
  data: ChartRow[]
}

type ChartQueryOptions<TData extends ChartResponse> = (
  id: string,
  query?: ChartPeriodQuery,
) => QueryExecuteOptions<TData, Error, TData, TData, QueryKey>

export const CHART_TRANSLATION_SELECTOR_MAP = {
  'analysis.activeUsers.explanation': ($) => $['analysis.activeUsers.explanation'],
  'analysis.activeUsers.title': ($) => $['analysis.activeUsers.title'],
  'analysis.avgResponseTime.explanation': ($) => $['analysis.avgResponseTime.explanation'],
  'analysis.avgResponseTime.title': ($) => $['analysis.avgResponseTime.title'],
  'analysis.avgSessionInteractions.explanation': ($) =>
    $['analysis.avgSessionInteractions.explanation'],
  'analysis.avgSessionInteractions.title': ($) => $['analysis.avgSessionInteractions.title'],
  'analysis.avgUserInteractions.explanation': ($) => $['analysis.avgUserInteractions.explanation'],
  'analysis.avgUserInteractions.title': ($) => $['analysis.avgUserInteractions.title'],
  'analysis.ms': ($) => $['analysis.ms'],
  'analysis.tokenPS': ($) => $['analysis.tokenPS'],
  'analysis.tokenUsage.explanation': ($) => $['analysis.tokenUsage.explanation'],
  'analysis.tokenUsage.title': ($) => $['analysis.tokenUsage.title'],
  'analysis.totalConversations.explanation': ($) => $['analysis.totalConversations.explanation'],
  'analysis.totalConversations.title': ($) => $['analysis.totalConversations.title'],
  'analysis.totalMessages.explanation': ($) => $['analysis.totalMessages.explanation'],
  'analysis.totalMessages.title': ($) => $['analysis.totalMessages.title'],
  'analysis.tps.explanation': ($) => $['analysis.tps.explanation'],
  'analysis.tps.title': ($) => $['analysis.tps.title'],
  'analysis.userSatisfactionRate.explanation': ($) =>
    $['analysis.userSatisfactionRate.explanation'],
  'analysis.userSatisfactionRate.title': ($) => $['analysis.userSatisfactionRate.title'],
} satisfies Record<string, SelectorParam<'appOverview'>>

type ChartTranslationKey = keyof typeof CHART_TRANSLATION_SELECTOR_MAP

export type BizChartConfig<TData extends ChartResponse> = {
  chartType: keyof typeof CHART_TYPE_CONFIG
  titleKey: ChartTranslationKey
  explanationKey: ChartTranslationKey
  queryOptions: ChartQueryOptions<TData>
  valueKey?: string
  emptyValueKey?: string
  yMaxWhenEmpty: number
  isAvg?: boolean
  unitKey?: ChartTranslationKey
  className?: string
}

const MessagesChart: BizChartConfig<ChartResponse> = {
  chartType: 'messages',
  titleKey: 'analysis.totalMessages.title',
  explanationKey: 'analysis.totalMessages.explanation',
  queryOptions: (id, query) =>
    consoleQuery.apps.byAppId.statistics.dailyMessages.get.queryOptions({
      input: { params: { app_id: id }, query },
    }),
  valueKey: 'message_count',
  emptyValueKey: 'message_count',
  yMaxWhenEmpty: 500,
}

const ConversationsChart: BizChartConfig<ChartResponse> = {
  chartType: 'conversations',
  titleKey: 'analysis.totalConversations.title',
  explanationKey: 'analysis.totalConversations.explanation',
  queryOptions: (id, query) =>
    consoleQuery.apps.byAppId.statistics.dailyConversations.get.queryOptions({
      input: { params: { app_id: id }, query },
    }),
  valueKey: 'conversation_count',
  emptyValueKey: 'conversation_count',
  yMaxWhenEmpty: 500,
}

const EndUsersChart: BizChartConfig<ChartResponse> = {
  chartType: 'endUsers',
  titleKey: 'analysis.activeUsers.title',
  explanationKey: 'analysis.activeUsers.explanation',
  queryOptions: (id, query) =>
    consoleQuery.apps.byAppId.statistics.dailyEndUsers.get.queryOptions({
      input: { params: { app_id: id }, query },
    }),
  valueKey: 'terminal_count',
  emptyValueKey: 'terminal_count',
  yMaxWhenEmpty: 500,
}

const AvgSessionInteractions: BizChartConfig<ChartResponse> = {
  chartType: 'conversations',
  titleKey: 'analysis.avgSessionInteractions.title',
  explanationKey: 'analysis.avgSessionInteractions.explanation',
  queryOptions: (id, query) =>
    consoleQuery.apps.byAppId.statistics.averageSessionInteractions.get.queryOptions({
      input: { params: { app_id: id }, query },
    }),
  valueKey: 'interactions',
  emptyValueKey: 'interactions',
  yMaxWhenEmpty: 500,
  isAvg: true,
}

const AvgResponseTime: BizChartConfig<ChartResponse> = {
  chartType: 'conversations',
  titleKey: 'analysis.avgResponseTime.title',
  explanationKey: 'analysis.avgResponseTime.explanation',
  queryOptions: (id, query) =>
    consoleQuery.apps.byAppId.statistics.averageResponseTime.get.queryOptions({
      input: { params: { app_id: id }, query },
    }),
  valueKey: 'latency',
  emptyValueKey: 'latency',
  yMaxWhenEmpty: 500,
  isAvg: true,
  unitKey: 'analysis.ms',
}

const TokenPerSecond: BizChartConfig<ChartResponse> = {
  chartType: 'conversations',
  titleKey: 'analysis.tps.title',
  explanationKey: 'analysis.tps.explanation',
  queryOptions: (id, query) =>
    consoleQuery.apps.byAppId.statistics.tokensPerSecond.get.queryOptions({
      input: { params: { app_id: id }, query },
    }),
  valueKey: 'tps',
  emptyValueKey: 'tps',
  yMaxWhenEmpty: 100,
  isAvg: true,
  unitKey: 'analysis.tokenPS',
  className: 'min-w-0',
}

const UserSatisfactionRate: BizChartConfig<ChartResponse> = {
  chartType: 'endUsers',
  titleKey: 'analysis.userSatisfactionRate.title',
  explanationKey: 'analysis.userSatisfactionRate.explanation',
  queryOptions: (id, query) =>
    consoleQuery.apps.byAppId.statistics.userSatisfactionRate.get.queryOptions({
      input: { params: { app_id: id }, query },
    }),
  valueKey: 'rate',
  emptyValueKey: 'rate',
  yMaxWhenEmpty: 1000,
  isAvg: true,
  className: 'h-full',
}

const CostChart: BizChartConfig<ChartResponse> = {
  chartType: 'costs',
  titleKey: 'analysis.tokenUsage.title',
  explanationKey: 'analysis.tokenUsage.explanation',
  queryOptions: (id, query) =>
    consoleQuery.apps.byAppId.statistics.tokenCosts.get.queryOptions({
      input: { params: { app_id: id }, query },
    }),
  valueKey: 'token_count',
  emptyValueKey: 'token_count',
  yMaxWhenEmpty: 100,
}

const WorkflowMessagesChart: BizChartConfig<ChartResponse> = {
  chartType: 'conversations',
  titleKey: 'analysis.totalMessages.title',
  explanationKey: 'analysis.totalMessages.explanation',
  queryOptions: (id, query) =>
    consoleQuery.apps.byAppId.workflow.statistics.dailyConversations.get.queryOptions({
      input: { params: { app_id: id }, query },
    }),
  valueKey: 'runs',
  emptyValueKey: 'runs',
  yMaxWhenEmpty: 500,
}

const WorkflowDailyTerminalsChart: BizChartConfig<ChartResponse> = {
  chartType: 'endUsers',
  titleKey: 'analysis.activeUsers.title',
  explanationKey: 'analysis.activeUsers.explanation',
  queryOptions: (id, query) =>
    consoleQuery.apps.byAppId.workflow.statistics.dailyTerminals.get.queryOptions({
      input: { params: { app_id: id }, query },
    }),
  valueKey: 'terminal_count',
  emptyValueKey: 'terminal_count',
  yMaxWhenEmpty: 500,
}

const WorkflowCostChart: BizChartConfig<ChartResponse> = {
  chartType: 'workflowCosts',
  titleKey: 'analysis.tokenUsage.title',
  explanationKey: 'analysis.tokenUsage.explanation',
  queryOptions: (id, query) =>
    consoleQuery.apps.byAppId.workflow.statistics.tokenCosts.get.queryOptions({
      input: { params: { app_id: id }, query },
    }),
  valueKey: 'token_count',
  emptyValueKey: 'token_count',
  yMaxWhenEmpty: 100,
}

const AvgUserInteractions: BizChartConfig<ChartResponse> = {
  chartType: 'conversations',
  titleKey: 'analysis.avgUserInteractions.title',
  explanationKey: 'analysis.avgUserInteractions.explanation',
  queryOptions: (id, query) =>
    consoleQuery.apps.byAppId.workflow.statistics.averageAppInteractions.get.queryOptions({
      input: { params: { app_id: id }, query },
    }),
  valueKey: 'interactions',
  emptyValueKey: 'interactions',
  yMaxWhenEmpty: 500,
  isAvg: true,
}

const workflowCharts = [
  WorkflowMessagesChart,
  WorkflowDailyTerminalsChart,
  WorkflowCostChart,
  AvgUserInteractions,
]

const completionCharts = [
  ConversationsChart,
  EndUsersChart,
  AvgResponseTime,
  TokenPerSecond,
  UserSatisfactionRate,
  CostChart,
]

const chatCharts = [
  ConversationsChart,
  EndUsersChart,
  AvgSessionInteractions,
  TokenPerSecond,
  UserSatisfactionRate,
  CostChart,
  MessagesChart,
]

export function getOverviewChartConfigs(appMode: AppDetailWithSite['mode']) {
  return appMode === 'workflow'
    ? workflowCharts
    : appMode === 'completion'
      ? completionCharts
      : chatCharts
}

export function getOverviewChartQueryOptions(
  id: string,
  appMode: AppDetailWithSite['mode'],
  query?: ChartPeriodQuery,
) {
  return getOverviewChartConfigs(appMode).map((config) => config.queryOptions(id, query))
}
