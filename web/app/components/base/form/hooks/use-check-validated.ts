import type { AnyFormApi } from '@tanstack/react-form'
import type { FormSchema } from '@/app/components/base/form/types'
import { useCallback } from 'react'
import { toast } from '@/app/notifications'
import { matchesShowOn } from '../utils/show-on'

export const useCheckValidated = (
  form: AnyFormApi,
  FormSchemas: FormSchema[],
  onInvalidField?: (name: string) => void,
) => {
  const checkValidated = useCallback(() => {
    const allError = form?.getAllErrors()
    const values = form.state.values
    if (allError) {
      const fields = allError.fields
      let firstInvalidField: string | undefined
      const fieldNames = [
        ...new Set([...FormSchemas.map((schema) => schema.name), ...Object.keys(fields)]),
      ]
      const errorArray = fieldNames.reduce((acc: string[], key: string) => {
        const currentSchema = FormSchemas.find((schema) => schema.name === key)
        const errors: any[] = matchesShowOn(currentSchema?.show_on, values)
          ? (fields[key]?.errors ?? [])
          : []
        if (errors.length && firstInvalidField === undefined) firstInvalidField = key
        return [...acc, ...errors]
      }, [] as string[])
      if (errorArray.length) {
        toast.error(errorArray[0])
        if (firstInvalidField !== undefined) onInvalidField?.(firstInvalidField)
        return false
      }
      return true
    }
    return true
  }, [form, FormSchemas, onInvalidField])
  return {
    checkValidated,
  }
}
