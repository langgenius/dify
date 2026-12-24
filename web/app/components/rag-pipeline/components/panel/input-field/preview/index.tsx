import type { Datasource } from '../../test-run/types'
import { Separator } from '@langgenius/dify-ui/separator'
import { useState } from 'react'
import DataSource from './data-source'
import ProcessDocuments from './process-documents'

const PreviewPanel = () => {
  const [datasource, setDatasource] = useState<Datasource>()

  return (
    <div className="flex flex-col">
      {/* Data source form Preview */}
      <DataSource onSelect={setDatasource} dataSourceNodeId={datasource?.nodeId || ''} />
      <div className="px-4 py-2">
        <Separator orientation="horizontal" className="my-2 h-[0.5px] bg-divider-subtle" />
      </div>
      {/* Process documents form Preview */}
      <ProcessDocuments dataSourceNodeId={datasource?.nodeId || ''} />
    </div>
  )
}

export default PreviewPanel
