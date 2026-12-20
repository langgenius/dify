import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'

export function TabsDisabledDemo() {
  return (
    <Tabs defaultValue="documents" className="w-full max-w-96">
      <TabsList aria-label="Knowledge base sections" className="border-b border-divider-subtle">
        <TabsTab value="documents">Documents</TabsTab>
        <TabsTab value="retrieval">Retrieval testing</TabsTab>
        <TabsTab value="pipeline" disabled>
          Pipeline
        </TabsTab>
        <TabsIndicator />
      </TabsList>
      <TabsPanel
        value="documents"
        className="mt-1 rounded-lg px-2 py-3 system-sm-regular text-text-secondary"
      >
        24 documents, 3 still indexing.
      </TabsPanel>
      <TabsPanel
        value="retrieval"
        className="mt-1 rounded-lg px-2 py-3 system-sm-regular text-text-secondary"
      >
        Run a query against the index and inspect the chunks it returns.
      </TabsPanel>
    </Tabs>
  )
}
