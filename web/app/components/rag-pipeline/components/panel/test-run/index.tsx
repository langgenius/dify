import DataSourceProvider from '@/app/components/datasets/documents/create-from-pipeline/data-source/store/provider'
import { useStore } from '@/app/components/workflow/store/workflow'
import Header from './header'
import Preparation from './preparation'
import Result from './result'

const TestRunPanel = () => {
  const isPreparingDataSource = useStore((state) => state.isPreparingDataSource)

  return (
    <div className="nokey relative flex h-full w-120 flex-col rounded-s-2xl border-y-[0.5px] border-s-[0.5px] border-components-panel-border bg-components-panel-bg shadow-xl shadow-shadow-shadow-1">
      <Header />
      {isPreparingDataSource ? (
        <DataSourceProvider>
          <Preparation />
        </DataSourceProvider>
      ) : (
        <Result />
      )}
    </div>
  )
}

export default TestRunPanel
