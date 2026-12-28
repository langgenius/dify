import type { FragmentStreamEventResponse } from '@dify/contracts/api/console/apps/types.gen'
import { setupFakeApi } from '@/test/fake-api'

export const identifier = 'vendor/tavily:1.0.0@digest'
export const fake = setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
        modelProviders: {
          byProvider: {
            models: {
              parameterRules: {
                get: () => ({
                  data: [
                    {
                      name: 'reasoning_effort',
                      type: 'string',
                      label: { en_US: 'Reasoning effort' },
                      options: ['low', 'high', 'max'],
                      default: 'high',
                    },
                  ],
                }),
              },
            },
          },
        },
        plugin: {
          install: { marketplace: { post: () => ({ all_installed: true, task_id: '' }) } },
        },
        tools: { builtin: { get: () => [] } },
      },
    },
    apps: {
      byAppId: {
        workflowDictation: {
          post: () => ({ text: 'move Search here' }),
        },
        workflowFragment: {
          async *post(): AsyncGenerator<FragmentStreamEventResponse> {
            yield {
              event: 'result',
              model: 'demo',
              provider: 'plugin',
              plan: { operations: [{ kind: 'move', id: 's' }] },
            }
          },
        },
        workflows: {
          draft: {
            environmentVariables: {
              post: () => ({ result: 'success' }),
            },
            conversationVariables: {
              post: () => ({ result: 'success' }),
            },
          },
        },
      },
    },
  },
}))
