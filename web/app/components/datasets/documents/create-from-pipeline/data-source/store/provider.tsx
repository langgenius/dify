import { useState } from 'react'
import { createDataSourceStore, DataSourceContext } from './'

type DataSourceProviderProps = {
  children: React.ReactNode
}

const DataSourceProvider = ({ children }: DataSourceProviderProps) => {
  const [store] = useState(createDataSourceStore)

  return <DataSourceContext value={store}>{children}</DataSourceContext>
}

export default DataSourceProvider
