import { useRefWithInit } from '@langgenius/dify-ui/use-ref-with-init'
import { createDataSourceStore, DataSourceContext } from './'

type DataSourceProviderProps = {
  children: React.ReactNode
}

const DataSourceProvider = ({ children }: DataSourceProviderProps) => {
  const storeRef = useRefWithInit(createDataSourceStore)

  return (
    <DataSourceContext.Provider value={storeRef.current}>{children}</DataSourceContext.Provider>
  )
}

export default DataSourceProvider
