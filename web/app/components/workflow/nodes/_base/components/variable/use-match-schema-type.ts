import { useQuery } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'

const useMatchSchemaType = () => {
  const { data: schemaTypeDefinitions, isLoading } = useQuery(
    consoleQuery.spec.schemaDefinitions.get.queryOptions(),
  )

  return {
    isLoading,
    schemaTypeDefinitions,
  }
}

export default useMatchSchemaType
