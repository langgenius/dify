import { CodeLanguage } from '@/app/components/workflow/nodes/code/types'

export const languageMap = {
  [CodeLanguage.javascript]: 'javascript',
  [CodeLanguage.python3]: 'python',
  [CodeLanguage.json]: 'json',
}

export const serializeCodeEditorValue = (
  value?: string | object,
  isJSONStringifyBeauty?: boolean,
): string => {
  if (value == null) return ''

  if (!isJSONStringifyBeauty) {
    if (typeof value === 'string') return value
    try {
      return JSON.stringify(value, null, 2)
    } catch {
      return ''
    }
  }

  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return typeof value === 'string' ? value : ''
  }
}
