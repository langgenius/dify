import type { CloudPlan } from '@dify/contracts/api/console/features/types.gen'
import type { PlanInfo } from './type'

export const contactSalesUrl = 'https://vikgc6bnu1s.typeform.com/dify-business'
export const SELF_HOSTED_PLAN_URLS = {
  community: 'https://github.com/langgenius/dify',
  premium: 'https://aws.amazon.com/marketplace/pp/prodview-t22mebxzwjhu6',
  enterprise: contactSalesUrl,
} as const

export type SelfHostedPlan = keyof typeof SELF_HOSTED_PLAN_URLS

export const SANDBOX_VECTOR_SPACE_LIMIT_MB = 50

export const ALL_PLANS = {
  sandbox: {
    level: 1,
    price: 0,
    messageRequest: { count: 200, perMonth: false },
    appRuns: 500,
    teamMembers: 1,
    buildApps: 5,
    documents: 50,
    vectorSpace: `${SANDBOX_VECTOR_SPACE_LIMIT_MB}MB`,
    documentsRequestQuota: 10,
    documentProcessingPriority: 'standard',
    triggerEvents: { count: 1000, perMonth: false },
    workflowExecution: 'standard',
    logHistory: 30,
    appRequestRateLimit: 50,
  },
  professional: {
    level: 2,
    price: 59,
    messageRequest: { count: 5000, perMonth: true },
    appRuns: 'unlimited',
    teamMembers: 3,
    buildApps: 50,
    documents: 500,
    vectorSpace: '5GB',
    documentsRequestQuota: 100,
    documentProcessingPriority: 'priority',
    triggerEvents: { count: 20000, perMonth: true },
    workflowExecution: 'faster',
    logHistory: 'unlimited',
    appRequestRateLimit: 300,
  },
  team: {
    level: 3,
    price: 159,
    messageRequest: { count: 10000, perMonth: true },
    appRuns: 'unlimited',
    teamMembers: 50,
    buildApps: 200,
    documents: 5000,
    vectorSpace: '20GB',
    documentsRequestQuota: 1000,
    documentProcessingPriority: 'top-priority',
    triggerEvents: 'unlimited',
    workflowExecution: 'priority',
    logHistory: 'unlimited',
    appRequestRateLimit: 600,
  },
} satisfies Record<CloudPlan, PlanInfo>
