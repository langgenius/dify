import { snapshotDay, apps as workflows } from '../trigger-usage-demo/fixtures'

export const members = [
  { name: 'Lin Chen', email: 'lin@example.com', role: 'roleOwner', active: '12/19 17:48' },
  { name: 'Sam Patel', email: 'sam@example.com', role: 'roleEditor', active: '12/18 14:32' },
] as const

export const modes = ['workflow', 'advanced', 'chatbot', 'completion'] as const
export type Mode = (typeof modes)[number]

export const modeColors: Record<Mode, string> = {
  workflow: 'bg-util-colors-blue-blue-500',
  advanced: 'bg-util-colors-violet-violet-500',
  chatbot: 'bg-util-colors-teal-teal-500',
  completion: 'bg-util-colors-orange-orange-500',
}

export const modeBadgeColors: Record<Mode, string> = {
  workflow: 'bg-util-colors-blue-blue-50 text-util-colors-blue-blue-700',
  advanced: 'bg-util-colors-violet-violet-50 text-util-colors-violet-violet-700',
  chatbot: 'bg-util-colors-teal-teal-50 text-util-colors-teal-teal-700',
  completion: 'bg-util-colors-orange-orange-50 text-util-colors-orange-orange-700',
}

export type Resource = { name: string; zh: string; icon: string; color: string }
type App = Resource & { mode: Mode; updated: string; annotations: number }

const chat = {
  icon: 'i-ri-chat-3-line',
  color: 'bg-util-colors-teal-teal-50 text-util-colors-teal-teal-600',
}
const flow = {
  icon: 'i-ri-node-tree',
  color: 'bg-util-colors-violet-violet-50 text-util-colors-violet-violet-600',
}
const text = {
  icon: 'i-ri-file-text-line',
  color: 'bg-util-colors-orange-orange-50 text-util-colors-orange-orange-600',
}

const workflowUpdates = {
  orders: '12/19 17:23',
  inventory: '12/18 16:50',
  github: '12/16 10:38',
  support: '12/15 12:20',
  slack: '12/13 09:45',
  knowledge: '12/10 15:24',
}

// Reuse the six workflows shown in Trigger details. Billing excludes universal and agent-mode apps.
export const apps = (
  [
    ...workflows.map(({ id, name, zh, icon, color }): App => ({
      name,
      zh,
      icon,
      color,
      mode: 'workflow',
      annotations: 0,
      updated: workflowUpdates[id],
    })),
    {
      ...chat,
      name: 'Customer support',
      zh: '在线客服助手',
      mode: 'chatbot',
      updated: '12/19 14:32',
      annotations: 34,
    },
    {
      ...flow,
      name: 'Returns assistant',
      zh: '退换货助手',
      mode: 'advanced',
      updated: '12/18 11:12',
      annotations: 19,
    },
    {
      ...chat,
      name: 'Product advisor',
      zh: '产品选购顾问',
      mode: 'chatbot',
      updated: '12/17 09:04',
      annotations: 12,
    },
    {
      ...flow,
      name: 'Shipping tracker',
      zh: '物流查询助手',
      mode: 'advanced',
      updated: '12/13 18:02',
      annotations: 7,
    },
    {
      ...chat,
      name: 'New hire guide',
      zh: '新员工入职指南',
      mode: 'chatbot',
      updated: '12/12 09:30',
      annotations: 4,
    },
    {
      ...flow,
      name: 'Sales coach',
      zh: '销售培训助手',
      mode: 'advanced',
      updated: '12/09 10:38',
      annotations: 0,
    },
    {
      ...text,
      name: 'Review summaries',
      zh: '商品评价摘要',
      mode: 'completion',
      updated: '12/08 10:26',
      annotations: 0,
    },
    {
      ...text,
      name: 'Product copy',
      zh: '商品文案生成',
      mode: 'completion',
      updated: '11/28 13:21',
      annotations: 0,
    },
  ] satisfies App[]
).sort((a, b) => b.updated.localeCompare(a.updated))

// Legacy documents group by dataset. Billing already reads KnowledgeFS as one workspace total.
export const documentCounts = [
  { name: 'Product manuals', zh: '产品使用手册', count: 68 },
  { name: 'Customer service handbook', zh: '客服标准话术', count: 42 },
  { name: 'KnowledgeFS', zh: 'KnowledgeFS', workspaceTotal: true, count: 29 },
  { name: 'Shipping & returns', zh: '物流及售后政策', count: 21 },
  { name: 'Sales enablement', zh: '销售培训资料', count: 12 },
  { name: 'Onboarding', zh: '员工入职指南', count: 6 },
].map((row) => ({
  ...row,
  icon: row.workspaceTotal ? 'i-ri-folder-3-line' : 'i-ri-book-2-line',
  color: row.workspaceTotal
    ? 'bg-util-colors-indigo-indigo-50 text-util-colors-indigo-indigo-600'
    : 'bg-util-colors-teal-teal-50 text-util-colors-teal-teal-600',
}))

export const annotationCounts = apps
  .filter((app) => app.annotations > 0)
  .map((app) => ({ ...app, count: app.annotations }))
  .sort((a, b) => b.count - a.count)

export const totalCount = (rows: { count: number }[]) =>
  rows.reduce((sum, row) => sum + row.count, 0)

// Successful observations only. Missing dates are not zero-usage samples.
export const latestStorage = { day: snapshotDay, time: '17:56', mb: 326 }
export const storage = [
  { day: 1, time: '10:40', mb: 187 },
  { day: 4, time: '14:22', mb: 201 },
  { day: 6, time: '11:30', mb: 212 },
  { day: 10, time: '15:02', mb: 225 },
  { day: 12, time: '09:36', mb: 242 },
  { day: 13, time: '15:48', mb: 254 },
  { day: 14, time: '11:04', mb: 258 },
  { day: 16, time: '10:15', mb: 318 },
  { day: 16, time: '17:12', mb: 341 },
  { day: 17, time: '16:30', mb: 306 },
  { day: 18, time: '13:06', mb: 318 },
  latestStorage,
]
