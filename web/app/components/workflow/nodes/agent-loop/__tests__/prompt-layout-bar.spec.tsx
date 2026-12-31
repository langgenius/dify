import { describe, expect, it } from 'vitest'
import { extractPromptLayout } from '../prompt-layout-bar'

describe('extractPromptLayout', () => {
  it('builds Zone 1 (system + skills + tools), History turns, and Current Turn segments', () => {
    const model = extractPromptLayout({
      process_data: {
        prompt_layout: {
          context_id: 'default',
          epoch: 2,
          cache_control_enabled: true,
          max_context_tokens: 128000,
          estimated_tokens: 900,
          system_prompt: 'You are helpful.\n\n## Sandbox Workspace\n...\n\n## Available Managed Skills\n...',
          system_prompt_tokens: 100,
          system_sections: [
            { kind: 'system', label: 'System Prompt', content: 'You are helpful.', tokens: 20 },
            { kind: 'sandbox', label: 'Sandbox Workspace', content: '## Sandbox Workspace', tokens: 30 },
            { kind: 'skills', label: 'Managed Skills', content: '## Available Managed Skills', tokens: 50 },
          ],
          tools: [
            {
              name: 'sandbox_exec',
              provider_type: 'sandbox',
              provider_id: 'agent_sandbox',
              description: 'Run shell script',
              parameters: { type: 'object', properties: { script: { type: 'string' } } },
              tokens: 120,
            },
          ],
          tools_tokens: 120,
          history_entry_count: 4,
          entries: [
            {
              entry_id: 'e0:0',
              turn_id: 'turn-1',
              step_index: 0,
              role: 'user',
              is_history: true,
              content: 'First question',
              estimated_tokens: 15,
              tool_calls: [],
            },
            {
              entry_id: 'e0:1',
              turn_id: 'turn-1',
              step_index: 0,
              role: 'assistant',
              is_history: true,
              content: 'First answer',
              estimated_tokens: 25,
              tool_calls: [],
            },
            {
              entry_id: 'e1:0',
              turn_id: 'turn-2',
              step_index: 0,
              role: 'user',
              is_history: true,
              content: 'Second question',
              estimated_tokens: 20,
              tool_calls: [],
            },
            {
              entry_id: 'e1:1',
              turn_id: 'turn-2',
              step_index: 0,
              role: 'assistant',
              is_history: true,
              content: 'Second answer',
              estimated_tokens: 30,
              tool_calls: [],
            },
            {
              entry_id: 'e2:0',
              turn_id: 'turn-3',
              step_index: 0,
              role: 'user',
              is_history: false,
              content: 'Current turn question',
              estimated_tokens: 18,
              tool_calls: [],
            },
            {
              entry_id: 'e2:1',
              turn_id: 'turn-3',
              step_index: 0,
              role: 'assistant',
              is_history: false,
              content: '',
              estimated_tokens: 50,
              tool_calls: [{ id: 'tc1', function: { name: 'sandbox_exec', arguments: '{}' } }],
            },
            {
              entry_id: 'e2:2',
              turn_id: 'turn-3',
              step_index: 0,
              role: 'tool',
              name: 'sandbox_exec',
              tool_call_id: 'tc1',
              is_history: false,
              content: '{"exit_code":0,"output":"ok"}',
              estimated_tokens: 32,
            },
          ],
        },
      },
    })

    expect(model).not.toBeNull()
    expect(model!.hasFullLayout).toBe(true)
    expect(model!.historyTurnsCount).toBe(2)
    expect(model!.segments.map((s) => s.kind)).toEqual([
      'system',
      'skills',
      'tools',
      'history',
      'history',
      'user',
      'assistant',
      'tool',
    ])
    expect(model!.segments[0]?.systemSections).toHaveLength(2)
    expect(model!.segments[2]?.toolsList?.[0]?.parameters).toEqual({
      type: 'object',
      properties: { script: { type: 'string' } },
    })
    expect(model!.segments[2]?.isCacheBreakpointAfter).toBe(true)
    expect(model!.segments[3]?.historyMessages).toHaveLength(2)
    expect(model!.segments[4]?.historyMessages).toHaveLength(2)
    expect(model!.segments[7]?.isCacheBreakpointAfter).toBe(true)
    expect(model!.totalTokens).toBe(50 + 50 + 120 + 40 + 50 + 18 + 50 + 32)
  })

  it('parses JSON-stringified process_data cleanly', () => {
    const model = extractPromptLayout({
      process_data: JSON.stringify({
        prompt_layout: {
          system_prompt: 'Sys',
          system_prompt_tokens: 10,
          tools: [],
          tools_tokens: 0,
          history_entry_count: 0,
          entries: [{ entry_id: 'u1', role: 'user', content: 'Hi', estimated_tokens: 5 }],
        },
      }),
    })

    expect(model).not.toBeNull()
    expect(model!.hasFullLayout).toBe(true)
    expect(model!.segments.map((s) => s.kind)).toEqual(['system', 'user'])
  })

  it('falls back cleanly to outputs.messages for older runs without process_data.prompt_layout', () => {
    const model = extractPromptLayout({
      outputs: {
        messages: [
          { entry_id: 'e0:0', step_index: 0, role: 'user', content: 'Find a movie' },
          {
            entry_id: 'e0:1',
            step_index: 0,
            role: 'tool',
            name: 'sandbox_exec',
            is_error: true,
            content: 'Permission denied',
          },
        ],
      },
    })

    expect(model).not.toBeNull()
    expect(model!.hasFullLayout).toBe(false)
    expect(model!.segments).toHaveLength(2)
    expect(model!.segments[0]?.kind).toBe('user')
    expect(model!.segments[1]?.kind).toBe('tool_error')
  })
})
