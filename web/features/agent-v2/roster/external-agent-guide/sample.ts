/** Dify's rule-based sample agent: its Agent Card, and its reply to the card's first example. */
export const sampleAgent = {
  endpoint: 'https://byoa-template.dify.ai/t/b2b-lead-scoring/.well-known/agent-card.json',
  name: 'B2B Lead Scoring Agent',
  description:
    'Scores inbound B2B sales leads against RevOps ICP criteria (budget, authority, company scale, and urgency) and returns structured routing fields: score, tier, buying_signals, and recommended_action.',
  skill: 'Score & Qualify B2B Lead',
  request:
    'Lead: Sarah Chen, VP of Engineering at Acme FinTech (450 employees). Budget: $45,000/year. Looking to roll out an enterprise platform into production this quarter with SSO and SOC 2 compliance.',
  response: `### B2B Lead Qualification Report

- **Lead Score:** \`98 / 100\`
- **Priority Tier:** **Hot**
- **Recommended Action:** Assign to Account Executive immediately; book discovery call within 4 hours

#### Detected Buying Signals
- Strong budget capacity ($20k+ / enterprise)
- Senior decision-maker role
- Mid-market / Enterprise scale (450+ employees)
- Active timeline or production / security requirement

#### Qualification Notes / Gaps
- None detected

#### Suggested GTM Next Steps
1. Route immediately to an Enterprise/Mid-Market AE.
2. Send a tailored intro referencing their timeline and team scale.
3. Prepare a live product walkthrough and security/compliance overview.`,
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
