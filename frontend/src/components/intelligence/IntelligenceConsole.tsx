 'use client';

import { FormEvent, useEffect, useMemo, useRef, useState } from 'react';
import { agentApi } from '@/lib/api';
import type { AgentOpportunity, AgentRunRequest, AgentRunResponse } from '@/types';

type ChatRole = 'user' | 'agent' | 'system';

type ChatMessage = {
  id: string;
  role: ChatRole;
  content: string;
  timestamp: number;
};

type IntelligenceCard = {
  id: string;
  title: string;
  agency: string;
  matchScore: number;
  decision: string;
  winProbability: number;
  complexity: string;
  requirements: string[];
  why: string[];
  risks: string[];
  contactName: string;
  contactEmail: string;
  contactPriority: string;
  nextAction: string[];
  suggestedEmail: string;
  summary: string;
};

const STREAMING_STEPS = [
  'Interpreting your intent...',
  'Building company context...',
  'Scanning federal opportunities...',
  'Analyzing and scoring contracts...',
  'Finalizing bid decisions...',
];

const uid = () => `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;

const asPercent = (value?: number) => {
  if (value == null) return 0;
  return value <= 1 ? Math.round(value * 100) : Math.round(value);
};

const decisionClass = (decision: string) => {
  const d = decision.toUpperCase();
  if (d === 'BID') return 'decision-chip bid';
  if (d === 'SKIP') return 'decision-chip skip';
  return 'decision-chip review';
};

const sleep = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));

const systemCard = (status: string): IntelligenceCard => ({
  id: `system-${Date.now()}`,
  title: 'RFP OS CORE Pipeline Status',
  agency: 'System',
  matchScore: 0,
  decision: 'REVIEW',
  winProbability: 0,
  complexity: 'MODERATE',
  requirements: ['Pipeline execution in progress'],
  why: [status],
  risks: ['No decision output yet.'],
  contactName: 'Operations',
  contactEmail: 'ops@rfp-os-core.local',
  contactPriority: 'MEDIUM',
  nextAction: ['Submit intent to execute full decision cycle.'],
  suggestedEmail: 'System status only. No opportunity selected yet.',
  summary: status,
});

export default function IntelligenceConsole() {
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: uid(),
      role: 'agent',
      content:
        'RFP OS CORE online. Ask me what to pursue, paste an RFP URL, or describe your acquisition target profile.',
      timestamp: Date.now(),
    },
  ]);
  const [input, setInput] = useState('');
  const [cards, setCards] = useState<IntelligenceCard[]>([]);
  const [activeStep, setActiveStep] = useState<string>('Ready to scan opportunities.');
  const [isTyping, setIsTyping] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [lastAgentResponse, setLastAgentResponse] = useState<AgentRunResponse | null>(null);
  const [noMatchNotice, setNoMatchNotice] = useState<string | null>(null);

  const historyRef = useRef<HTMLDivElement | null>(null);

  const canSubmit = input.trim().length > 0 && !isLoading;

  useEffect(() => {
    if (!historyRef.current) return;
    historyRef.current.scrollTop = historyRef.current.scrollHeight;
  }, [messages, activeStep]);

  const cardCountLabel = useMemo(() => {
    if (!cards.length) return 'No intelligence cards yet';
    return `${cards.length} active intelligence ${cards.length === 1 ? 'card' : 'cards'}`;
  }, [cards.length]);

  const isMessageOnlyResponse = Boolean(lastAgentResponse?.message) && !(lastAgentResponse?.opportunities?.length);

  async function executePipeline(payload: AgentRunRequest) {
    if (isLoading) return;

    const query = (payload.query || '').trim();
    if (!query) return;

    setNoMatchNotice(null);

    const userMessage: ChatMessage = { id: uid(), role: 'user', content: query, timestamp: Date.now() };
    setMessages((prev) => [...prev, userMessage]);
    setInput('');
    setIsLoading(true);
    setIsTyping(true);
    setActiveStep(STREAMING_STEPS[0]);

    let stepIndex = 0;
    const stepTimer = window.setInterval(() => {
      stepIndex = Math.min(stepIndex + 1, STREAMING_STEPS.length - 1);
      setActiveStep(STREAMING_STEPS[stepIndex]);
    }, 1200);

    try {
      const agentResponse = await agentApi.runAgent(payload);

      setLastAgentResponse(agentResponse);

      const profileServices = (agentResponse.company_profile?.services as string[] | undefined) || [];
      const servicesLabel = profileServices.length ? profileServices.slice(0, 2).join(' + ') : 'your capabilities';

      setMessages((prev) => [
        ...prev,
        {
          id: uid(),
          role: 'agent',
          content: `Got it. Based on ${servicesLabel}, I scanned federal opportunities and prioritized the highest-relevance contracts.`,
          timestamp: Date.now(),
        },
      ]);

      if (agentResponse.message) {
        setCards([]);
        setNoMatchNotice(null);
        setMessages((prev) => [
          ...prev,
          { id: uid(), role: 'agent', content: agentResponse.message as string, timestamp: Date.now() },
        ]);
        setActiveStep('Autonomous analysis complete.');
        return;
      }

      const cardsFromAgent = (agentResponse.opportunities || []).map(mapAgentOpportunityToCard);
      setCards([]);

      if (!cardsFromAgent.length) {
        setNoMatchNotice('No strong source matches were found. Showing fallback opportunity set with clear risk annotations.');
      }

      for (const card of cardsFromAgent.slice(0, 5)) {
        setCards((prev) => [...prev, card]);
        await sleep(140);
      }

      const top = cardsFromAgent[0];
      const summary = top
        ? `Decision cycle complete. Top candidate is ${top.title} with ${top.matchScore}% match and ${top.decision} recommendation.`
        : 'Decision cycle complete. Returned fallback opportunities with explicit uncertainty and next actions.';

      setMessages((prev) => [
        ...prev,
        { id: uid(), role: 'agent', content: summary, timestamp: Date.now() },
      ]);

      setActiveStep('Intelligence stream complete.');
    } catch (error: unknown) {
      void error;
      const message = 'Unable to process request right now. Please run it again in a moment.';
      setMessages((prev) => [...prev, { id: uid(), role: 'system', content: message, timestamp: Date.now() }]);
      setActiveStep('Execution interrupted.');
    } finally {
      window.clearInterval(stepTimer);
      setIsTyping(false);
      setIsLoading(false);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const query = input.trim();
    if (!query || isLoading) return;

    const payload: AgentRunRequest = {
      query,
      company_description: query,
      company_domain: 'unknown',
    };

    setInput('');
    await executePipeline(payload);
  }

  return (
    <main className="console-root">
      <div className="console-background" aria-hidden="true" />
      <section className="console-shell">
        <div className="console-chat-panel">
          <div className="chat-header">
            <p className="eyebrow">RFP OS CORE</p>
            <h1>Decision Intelligence Console</h1>
            <p className="subtle">Human intent in. Tactical bid decisions out.</p>
          </div>

          <div className="chat-history" ref={historyRef}>
            {messages.map((message) => (
              <article
                key={message.id}
                className={`chat-bubble ${message.role} reveal`}
              >
                <p>{message.content}</p>
              </article>
            ))}

            <div className="stream-state reveal">
              <span className="stream-label">Live Engine State</span>
              <p>{activeStep}</p>
              {isTyping && (
                <div className="typing-indicator" aria-label="Agent typing">
                  <span />
                  <span />
                  <span />
                </div>
              )}
            </div>
          </div>

          <form className="chat-input-wrap" onSubmit={handleSubmit}>
            <input
              value={input}
              onChange={(event) => setInput(event.target.value)}
              placeholder="Paste an RFP URL or ask: Find high-probability cybersecurity bids in VA"
              disabled={isLoading}
            />
            <button type="submit" disabled={!canSubmit}>
              Deploy
            </button>
          </form>
        </div>

        <div className="console-output-panel">
          <header className="output-header reveal">
            <div>
              <p className="eyebrow">Intelligence Output Engine</p>
              <h2>Live Opportunity Decisions</h2>
            </div>
            <p className="card-count">{cardCountLabel}</p>
          </header>

          {lastAgentResponse?.company_profile && (
            <section className="agent-brief reveal">
              <p className="section-title">COMPANY PROFILE SNAPSHOT</p>
              <p>
                Domain: {String(lastAgentResponse.company_profile.domain || 'undisclosed-company')} · Focus: {(lastAgentResponse.company_profile.industry_focus as string[] | undefined)?.join(', ') || 'Government'}
              </p>
            </section>
          )}

          {noMatchNotice && (
            <section className="agent-brief reveal">
              <p className="section-title">MATCH STATUS</p>
              <p>{noMatchNotice}</p>
            </section>
          )}

          <section className="cards-grid">
            {!isMessageOnlyResponse && (cards.length ? cards : [systemCard(activeStep)]).map((card, index) => (
                <article
                  key={card.id}
                  className="intel-card reveal"
                  style={{ animationDelay: `${Math.min(index * 90, 540)}ms` }}
                >
                  <div className="intel-top">
                    <div>
                      <h3>{card.title}</h3>
                      <p className="agency">{card.agency}</p>
                    </div>
                    <span className={decisionClass(card.decision)}>{card.decision}</span>
                  </div>

                  <div className="metric-row">
                    <div>
                      <p className="label">Match Score</p>
                      <p className="value">{card.matchScore}%</p>
                    </div>
                    <div>
                      <p className="label">Win Probability</p>
                      <p className="value">{card.winProbability}%</p>
                    </div>
                    <div>
                      <p className="label">Complexity</p>
                      <p className="value">{card.complexity}</p>
                    </div>
                  </div>

                  <div className="intel-section">
                    <p className="section-title">SUMMARY</p>
                    <p className="summary-copy">{card.summary}</p>
                  </div>

                  <div className="intel-section">
                    <p className="section-title">WHY THIS MATCH</p>
                    <ul>
                      {card.why.slice(0, 3).map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>

                  <div className="intel-section">
                    <p className="section-title">RISKS</p>
                    <ul>
                      {card.risks.slice(0, 3).map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>

                  <div className="intel-section">
                    <p className="section-title">REQUIREMENTS</p>
                    <ul>
                      {card.requirements.slice(0, 3).map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>

                  <div className="intel-footer-grid">
                    <div>
                      <p className="section-title">CONTACT</p>
                      <p>{card.contactName}</p>
                      <p className="muted">{card.contactEmail}</p>
                      <p className="muted">Priority: {card.contactPriority}</p>
                    </div>
                    <div>
                      <p className="section-title">NEXT ACTION</p>
                      <ul className="next-actions">
                        {card.nextAction.slice(0, 2).map((item) => (
                          <li key={item}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  </div>

                  <div className="intel-section">
                    <p className="section-title">SUGGESTED EMAIL</p>
                    <pre className="suggested-email">{card.suggestedEmail}</pre>
                  </div>
                </article>
              ))}
          </section>
        </div>
      </section>
    </main>
  );
}

function mapAgentOpportunityToCard(item: AgentOpportunity): IntelligenceCard {
  return {
    id: item.id,
    title: item.title,
    agency: item.agency,
    matchScore: Math.max(0, Math.min(100, Math.round(item.match_score || 0))),
    decision: item.decision || 'REVIEW',
    winProbability: Math.max(0, Math.min(100, asPercent(item.win_probability))),
    complexity: item.complexity || 'MODERATE',
    requirements: item.requirements?.length ? item.requirements : ['Review full solicitation document package.'],
    why: item.why?.length ? item.why : ['Decision engine indicates strategic fit for current company profile.'],
    risks: item.risks?.length ? item.risks : ['No additional risk detail supplied by pipeline.'],
    contactName: item.contact?.name || 'Not provided by source',
    contactEmail: item.contact?.email || 'Not provided by source',
    contactPriority: item.contact?.priority || 'MEDIUM',
    nextAction: item.next_steps?.length ? item.next_steps : ['Execute internal go/no-go review.'],
    suggestedEmail: item.suggested_email,
    summary: item.summary,
  };
}
