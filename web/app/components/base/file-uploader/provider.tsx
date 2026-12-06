import type { FileEntity } from './types'
import { useEffect, useState } from 'react'
import { createFileStore, FileContext } from './store'

type FileProviderProps = {
  children: React.ReactNode
  value?: FileEntity[]
  onChange?: (files: FileEntity[]) => void
}
export const FileContextProvider = ({ children, value, onChange }: FileProviderProps) => {
  const [store] = useState(() => createFileStore(value, onChange))

  useEffect(() => {
    store.setState({ isActive: true })
    return () => {
      store.setState({ isActive: false })
    }
  }, [store])

  return <FileContext.Provider value={store}>{children}</FileContext.Provider>
}
