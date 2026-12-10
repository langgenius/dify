import { useStore } from '@/app/components/workflow/store/workflow'

const useWorkflowNodes = () => useStore((s) => s.nodes)

export default useWorkflowNodes
