import type {
  AgentLogListResponse,
  AgentLogSourceListResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import { createInstance } from 'i18next'
import agentV2 from '@/i18n/locales/en-US/agent-v-2.json'
import appLog from '@/i18n/locales/en-US/app-log.json'
import common from '@/i18n/locales/en-US/common.json'

export const emptyLogs: AgentLogListResponse = {
  data: [],
  has_more: false,
  limit: 10,
  page: 1,
  total: 0,
}

export const emptySources: AgentLogSourceListResponse = { data: [], groups: [] }
export const endUserId = '318c3264-a6bc-4e08-ade7-5537a5fa5e49'

export async function createLogsI18n() {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { agentV2, appLog, common } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  return i18n
}
