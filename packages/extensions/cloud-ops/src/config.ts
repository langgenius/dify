import { env } from '@dify/web-sdk/utils'

const getStringConfig = (value: string | undefined, fallback: string) => value ?? fallback

export const ZENDESK_WIDGET_KEY = getStringConfig(env.NEXT_PUBLIC_ZENDESK_WIDGET_KEY, '')
export const ZENDESK_FIELD_IDS = {
  ENVIRONMENT: getStringConfig(env.NEXT_PUBLIC_ZENDESK_FIELD_ID_ENVIRONMENT, ''),
  VERSION: getStringConfig(env.NEXT_PUBLIC_ZENDESK_FIELD_ID_VERSION, ''),
  EMAIL: getStringConfig(env.NEXT_PUBLIC_ZENDESK_FIELD_ID_EMAIL, ''),
  WORKSPACE_ID: getStringConfig(env.NEXT_PUBLIC_ZENDESK_FIELD_ID_WORKSPACE_ID, ''),
  PLAN: getStringConfig(env.NEXT_PUBLIC_ZENDESK_FIELD_ID_PLAN, ''),
}
