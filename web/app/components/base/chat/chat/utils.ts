import type { ChatItem } from '../types'
import type { InputForm } from './type'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import { getProcessedFiles } from '@/app/components/base/file-uploader/utils'
import { InputVarType } from '@/app/components/workflow/types'

function areChatItemsVisuallyEqual(prev: ChatItem, next: ChatItem): boolean {
  if (Object.is(prev, next)) return true
  for (const [key, value] of Object.entries(prev)) {
    if (key === 'children') continue
    if (!Object.is(value, next[key as keyof ChatItem])) return false
  }
  for (const [key, value] of Object.entries(next)) {
    if (key === 'children') continue
    if (!(key in prev) && value !== undefined) return false
  }
  return true
}

/**
 * Memo comparator for `<Question>` and `<Answer>`: skips re-rendering historical
 * messages even when tree helpers replace parent references (`children`) or sibling metadata,
 * while always re-rendering the actively streaming message (`responding === true`).
 */
export function areMessagePropsEqual<T extends { item: ChatItem; responding?: boolean }>(
  prev: T,
  next: T,
): boolean {
  if (next.responding) return false

  const nextRecord = next as Record<string, unknown>
  for (const [key, prevValue] of Object.entries(prev)) {
    const nextValue = nextRecord[key]
    if (key === 'item') {
      if (!areChatItemsVisuallyEqual(prev.item, next.item)) return false
      continue
    }
    if (!Object.is(prevValue, nextValue)) return false
  }
  for (const [key, nextValue] of Object.entries(next)) {
    if (!(key in prev) && nextValue !== undefined) return false
  }
  return true
}

export const processOpeningStatement = (
  openingStatement: string,
  inputs: Record<string, unknown>,
  inputsForm: InputForm[],
) => {
  if (!openingStatement) return openingStatement

  return openingStatement.replace(/\{\{([^}]+)\}\}/g, (match, key) => {
    const name = inputs[key]
    if (name !== undefined && name !== null && name !== '') {
      // has set value
      return String(name)
    }

    const valueObj = inputsForm.find((v) => v.variable === key)
    return valueObj ? `{{${valueObj.label}}}` : match
  })
}

export const processInputFileFromServer = (fileItem: Record<string, unknown>) => {
  return {
    type: fileItem.type,
    transfer_method: fileItem.transfer_method,
    url: fileItem.remote_url,
    upload_file_id: fileItem.related_id,
  }
}

const parseFileInputValue = (value: unknown): unknown => {
  if (typeof value !== 'string') return value

  try {
    const parsed = JSON.parse(value)
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) return parsed
  } catch {
    // Keep raw string values for non-JSON file inputs.
  }

  return value
}

const isServerFileValue = (value: unknown): value is Record<string, unknown> => {
  const normalized = parseFileInputValue(value)

  return (
    normalized != null &&
    typeof normalized === 'object' &&
    !Array.isArray(normalized) &&
    'transfer_method' in normalized
  )
}

export const getProcessedInputs = (inputs: Record<string, unknown>, inputsForm: InputForm[]) => {
  const processedInputs = { ...inputs }

  inputsForm.forEach((item) => {
    const inputValue = inputs[item.variable]
    // set boolean type default value
    if (item.type === InputVarType.checkbox) {
      processedInputs[item.variable] = !!inputValue
      return
    }

    if (inputValue == null) return

    if (item.type === InputVarType.singleFile) {
      if (inputValue === '') return
      const normalizedValue = parseFileInputValue(inputValue)
      if (isServerFileValue(normalizedValue))
        processedInputs[item.variable] = processInputFileFromServer(normalizedValue)
      else if (normalizedValue != null)
        processedInputs[item.variable] = getProcessedFiles([normalizedValue as FileEntity])[0]
    } else if (item.type === InputVarType.multiFiles) {
      if (inputValue === '') return
      const fileValues = (Array.isArray(inputValue) ? inputValue : [inputValue]).filter(
        (value) => value != null,
      )
      if (fileValues.length === 0) return

      if (isServerFileValue(fileValues[0]))
        processedInputs[item.variable] = fileValues.map((value) => {
          const normalized = parseFileInputValue(value)
          return processInputFileFromServer(
            isServerFileValue(normalized) ? normalized : (value as Record<string, unknown>),
          )
        })
      else processedInputs[item.variable] = getProcessedFiles(fileValues as FileEntity[])
    } else if (item.type === InputVarType.jsonObject) {
      // Prefer sending an object if the user entered valid JSON; otherwise keep the raw string.
      try {
        const v = typeof inputValue === 'string' ? JSON.parse(inputValue) : inputValue
        if (v && typeof v === 'object' && !Array.isArray(v)) processedInputs[item.variable] = v
        else processedInputs[item.variable] = inputValue
      } catch {
        // keep original string; backend will parse/validate
        processedInputs[item.variable] = inputValue
      }
    }
  })

  return processedInputs
}
