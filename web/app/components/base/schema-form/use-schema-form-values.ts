import type { FormSchema, SchemaFormValues } from './types'
import { useCallback, useRef, useState } from 'react'
import { getInitialSchemaValues, maskPristineSecretValues } from './utils'

export function useSchemaFormValues(
  schemas: readonly FormSchema[],
  initialOverrides?: SchemaFormValues,
) {
  const [values, setValues] = useState<SchemaFormValues>(() =>
    getInitialSchemaValues(schemas, initialOverrides),
  )
  const dirtyFieldsRef = useRef<Set<string>>(new Set())

  const handleValueChange = useCallback((name: string, value: unknown) => {
    dirtyFieldsRef.current.add(name)
    setValues((prev) => ({ ...prev, [name]: value }))
  }, [])

  const setFieldValue = useCallback((name: string, value: unknown) => {
    setValues((prev) => ({ ...prev, [name]: value }))
  }, [])

  const getSubmitValues = useCallback(
    (options?: { maskPristineSecrets?: boolean }): SchemaFormValues => {
      if (options?.maskPristineSecrets)
        return maskPristineSecretValues(schemas, values, dirtyFieldsRef.current)
      return values
    },
    [schemas, values],
  )

  return {
    values,
    setValues,
    handleValueChange,
    setFieldValue,
    getSubmitValues,
  }
}
