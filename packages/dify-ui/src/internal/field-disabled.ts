import * as React from 'react'

export const FieldDisabledContext = React.createContext(false)

export function useFieldDisabled() {
  return React.useContext(FieldDisabledContext)
}
