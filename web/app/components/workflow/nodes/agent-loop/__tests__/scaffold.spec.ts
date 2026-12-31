import { describe, expect, it } from 'vitest'
import { BlockEnum } from '@/app/components/workflow/types'
import { generateNewNode } from '@/app/components/workflow/utils/node'
import agentLoopDefault from '../default'
import { createDefaultAgentLoopScaffold } from '../scaffold'

describe('AgentLoop default canvas scaffold', () => {
  it('scaffolds a runnable default ReAct subgraph in workflow mode', () => {
    const scaffold = createDefaultAgentLoopScaffold({
      agentLoopId: 'al_1',
      isChatflow: false,
    })

    const types = scaffold.childNodes.map((n) => n.data.type)
    expect(types).toEqual([
      BlockEnum.AgentLoopStart,
      BlockEnum.LLM,
      BlockEnum.IfElse,
      BlockEnum.IntentExecutor,
      BlockEnum.AgentLoopEnd,
    ])
    expect(scaffold.childEdges).toHaveLength(4)

    const llmNode = scaffold.childNodes.find((n) => n.data.type === BlockEnum.LLM)!
    expect((llmNode.data as { use_loop_context?: boolean }).use_loop_context).toBe(true)
    expect((llmNode.data as { use_loop_tools?: boolean }).use_loop_tools).toBe(true)
  })

  it('automatically splices an Answer node, enables conversation persistence, and defaults sandbox enabled in Chatflow mode', () => {
    const { newNode, newChildNodes, newChildEdges } = generateNewNode({
      id: 'al_chat',
      isChatflow: true,
      data: {
        ...agentLoopDefault.defaultValue,
        type: BlockEnum.AgentLoop,
        title: 'Agent Loop',
        desc: '',
      },
      position: { x: 100, y: 100 },
    })

    expect((newNode.data as { persist_in_conversation?: boolean }).persist_in_conversation).toBe(true)
    const llmNode = newChildNodes?.find((n) => n.data.type === BlockEnum.LLM)
    expect((llmNode?.data as { prompt_template?: { text?: string }[] })?.prompt_template?.[0]?.text).toBe(
      '{{#sys.query#}}',
    )
    const execNode = newChildNodes?.find((n) => n.data.type === BlockEnum.IntentExecutor)
    expect((execNode?.data as { tool_calls_selector?: string[] })?.tool_calls_selector).toEqual([
      llmNode!.id,
      'tool_calls',
    ])
    expect((newNode.data as { sandbox?: { enabled?: boolean; mode?: string } }).sandbox).toMatchObject({
      enabled: true,
      mode: 'persistent',
    })
    expect(newChildNodes?.some((n) => n.data.type === BlockEnum.Answer)).toBe(true)
    expect(newChildEdges?.length).toBe(5)
  })
})
