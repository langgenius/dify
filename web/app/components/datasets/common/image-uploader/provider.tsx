import type { FileEntity } from './types'
import { useState } from 'react'
import { createFileStore, FileContext } from './store'

type FileProviderProps = {
  children: React.ReactNode
  value?: FileEntity[]
  onChange?: (files: FileEntity[]) => void
}
export const FileContextProvider = ({ children, value, onChange }: FileProviderProps) => {
  const [store] = useState(() => createFileStore(value, onChange))

  return <FileContext.Provider value={store}>{children}</FileContext.Provider>
}
