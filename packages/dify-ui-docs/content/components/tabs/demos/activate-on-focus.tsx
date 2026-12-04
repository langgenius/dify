import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'

const languages = [
  {
    value: 'python',
    label: 'Python',
    code: "client.create_chat_message(inputs={}, query='Hello', user='abc-123')",
  },
  {
    value: 'node',
    label: 'Node.js',
    code: "await client.createChatMessage({}, 'Hello', 'abc-123')",
  },
  {
    value: 'curl',
    label: 'cURL',
    code: "curl -X POST 'https://api.dify.ai/v1/chat-messages' -H 'Authorization: Bearer {api_key}'",
  },
]

export function TabsActivateOnFocusDemo() {
  return (
    <Tabs defaultValue="python" className="w-full max-w-96">
      <TabsList
        aria-label="Request example language"
        className="border-b border-divider-subtle"
        activateOnFocus
      >
        {languages.map((language) => (
          <TabsTab key={language.value} value={language.value}>
            {language.label}
          </TabsTab>
        ))}
        <TabsIndicator />
      </TabsList>
      {languages.map((language) => (
        <TabsPanel key={language.value} value={language.value} className="mt-1 rounded-lg p-2">
          <pre className="min-h-14 rounded-lg bg-background-section px-3 py-2.5 code-xs-regular wrap-break-word whitespace-pre-wrap text-text-secondary">
            <code>{language.code}</code>
          </pre>
        </TabsPanel>
      ))}
    </Tabs>
  )
}
