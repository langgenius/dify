'use client'
import type { MCPServerFormValue } from './mcp-server-form'
import type { MCPServerParam } from './mcp-server-param-item'
import type { MCPServerDetail } from '@/app/components/tools/types'
import { useMutation } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import { MCPServerForm } from './mcp-server-form'

type ModalProps = {
  appID: string
  latestParams?: MCPServerParam[]
  data?: MCPServerDetail
  show: boolean
  onHide: () => void
  appInfo?: {
    description?: string
  }
}

const MCPServerModal = ({ appID, latestParams = [], data, show, onHide, appInfo }: ModalProps) => {
  const { mutate: createMCPServer, isPending: creating } = useMutation(
    consoleQuery.apps.byAppId.server.post.mutationOptions({ onSuccess: () => onHide() }),
  )
  const { mutate: updateMCPServer, isPending: updating } = useMutation(
    consoleQuery.apps.byAppId.server.put.mutationOptions({ onSuccess: () => onHide() }),
  )

  const submit = ({ description, parameters }: MCPServerFormValue) => {
    if (!data) {
      const body: {
        description?: string
        parameters: Record<string, string>
      } = { parameters }

      if (description.trim()) body.description = description

      createMCPServer({ params: { app_id: appID }, body })
    } else {
      updateMCPServer({
        params: { app_id: appID },
        body: { id: data.id, parameters, description },
      })
    }
  }

  return (
    <MCPServerForm
      show={show}
      editing={Boolean(data)}
      defaultDescription={data?.description || appInfo?.description || ''}
      defaultParameters={data?.parameters}
      latestParams={latestParams}
      pending={creating || updating}
      onHide={onHide}
      onSubmit={submit}
    />
  )
}

export default MCPServerModal
