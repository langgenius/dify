import ConfigurationView from './configuration-view'
import { useConfiguration } from './hooks/use-configuration'

const Configuration = () => {
  const viewModel = useConfiguration()
  return <ConfigurationView {...viewModel} />
}

export default Configuration
