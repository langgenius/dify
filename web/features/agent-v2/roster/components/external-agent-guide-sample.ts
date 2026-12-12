/** Dify's rule-based sample agent, as its Agent Card describes it. */
export const sampleAgent = {
  endpoint: 'https://byoa-template.dify.ai/t/b2b-lead-scoring/.well-known/agent-card.json',
  name: 'B2B Lead Scoring Agent',
  skill: 'Score & Qualify B2B Lead',
  request:
    'Lead: Sarah Chen, VP of Engineering at Acme FinTech (450 employees). Budget: $45,000/year. Looking to roll out an enterprise platform into production this quarter with SSO and SOC 2 compliance.',
}

/** Dify agents listed beside the sample in the node selector demo. */
export const sampleDifyAgents = [
  {
    name: 'Support Assistant',
    role: 'Customer support',
    icon: '🎧',
    background: 'var(--color-components-icon-bg-blue-soft)',
  },
  {
    name: 'Research Analyst',
    role: 'Market research',
    icon: '🔎',
    background: 'var(--color-components-icon-bg-indigo-soft)',
  },
]
