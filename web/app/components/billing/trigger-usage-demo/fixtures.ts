// Fixed snapshot at 18:00 on Dec 19, 2026 (UTC+8). The spike on Dec 16 is intentional.
export const sources = ['webhook', 'schedule', 'plugin'] as const
export type Source = (typeof sources)[number]

export const sourceColors: Record<Source, string> = {
  webhook: 'bg-util-colors-blue-blue-500',
  schedule: 'bg-util-colors-teal-teal-500',
  plugin: 'bg-util-colors-violet-violet-500',
}

export const sourceBadgeColors: Record<Source, string> = {
  webhook: 'bg-util-colors-blue-blue-50 text-util-colors-blue-blue-700',
  schedule: 'bg-util-colors-teal-teal-50 text-util-colors-teal-teal-700',
  plugin: 'bg-util-colors-violet-violet-50 text-util-colors-violet-violet-700',
}

export const apps = [
  {
    id: 'orders',
    name: 'Order sync',
    zh: '订单状态同步',
    source: 'webhook',
    icon: 'i-ri-shopping-bag-3-line',
    color: 'bg-util-colors-blue-blue-50 text-util-colors-blue-blue-600',
    daily: [
      183, 230, 147, 238, 352, 207, 192, 234, 242, 184, 261, 233, 185, 248, 412, 1695, 336, 219,
      163,
    ],
  },
  {
    id: 'inventory',
    name: 'Inventory monitor',
    zh: '库存预警',
    source: 'schedule',
    icon: 'i-ri-stack-line',
    color: 'bg-util-colors-teal-teal-50 text-util-colors-teal-teal-600',
    daily: [
      144, 144, 144, 144, 144, 144, 144, 144, 144, 144, 144, 144, 144, 144, 144, 288, 288, 288, 216,
    ],
  },
  {
    id: 'github',
    name: 'GitHub issue triage',
    zh: 'GitHub 工单分发',
    source: 'plugin',
    icon: 'i-ri-github-fill',
    color: 'bg-components-badge-bg-gray-soft text-text-primary',
    daily: [59, 78, 98, 65, 28, 23, 81, 95, 135, 79, 112, 42, 33, 103, 82, 163, 187, 159, 33],
  },
  {
    id: 'support',
    name: 'Support inbox',
    zh: '客服消息路由',
    source: 'webhook',
    icon: 'i-ri-customer-service-2-line',
    color: 'bg-util-colors-orange-orange-50 text-util-colors-orange-orange-600',
    daily: [52, 75, 61, 42, 102, 117, 64, 48, 63, 55, 72, 128, 115, 88, 79, 214, 57, 82, 96],
  },
  {
    id: 'slack',
    name: 'Slack feedback',
    zh: 'Slack 反馈收集',
    source: 'plugin',
    icon: 'i-ri-chat-3-line',
    color: 'bg-util-colors-violet-violet-50 text-util-colors-violet-violet-600',
    daily: [28, 31, 57, 49, 15, 11, 42, 54, 53, 17, 74, 18, 14, 65, 39, 104, 55, 0, 0],
  },
  {
    id: 'knowledge',
    name: 'Knowledge base sync',
    zh: '知识库增量同步',
    source: 'schedule',
    icon: 'i-ri-book-2-line',
    color: 'bg-util-colors-indigo-indigo-50 text-util-colors-indigo-indigo-600',
    daily: [24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 18],
  },
] as const

export type DemoApp = (typeof apps)[number]
export const days = apps[0].daily.map((_, index) => index + 1)
export const snapshotDay = days.length
export const formatDay = (day: number) => `12/${String(day).padStart(2, '0')}`
export const formatCount = (count: number) => count.toLocaleString('en-US')

export function usage(app: DemoApp, dates: number[]) {
  return dates.reduce((sum, day) => sum + (app.daily[day - 1] ?? 0), 0)
}

export const quota = {
  usage: apps.reduce((sum, app) => sum + usage(app, days), 0),
  limit: 20000,
  resetInDays: 32 - snapshotDay,
}

// Generate one page from the same per-app totals as the chart. Never build the full period's log.
export function getPage(
  dates: number[],
  selectedApps: readonly DemoApp[],
  offset: number,
  size: number,
) {
  const result: { app: DemoApp; time: string }[] = []
  for (const day of [...dates].reverse()) {
    const count = selectedApps.reduce((sum, app) => sum + (app.daily[day - 1] ?? 0), 0)
    if (offset >= count) {
      offset -= count
      continue
    }
    const seconds = (day === snapshotDay ? 18 : 24) * 3600
    const events = selectedApps
      .flatMap((app) => {
        const total = app.daily[day - 1] ?? 0
        return Array.from({ length: total }, (_, index) => {
          const start = Math.floor((index * seconds) / total)
          const jitter =
            app.source === 'schedule'
              ? 0
              : (index * 197 + day * 73 + app.id.length * 37) % Math.floor(seconds / total)
          return { app, second: start + jitter }
        })
      })
      .sort((a, b) => b.second - a.second)
    for (const event of events.slice(offset, offset + size - result.length)) {
      const time = new Date(event.second * 1000).toISOString().slice(11, 19)
      result.push({ app: event.app, time: `${formatDay(day)} ${time}` })
    }
    if (result.length === size) break
    offset = 0
  }
  return result
}
