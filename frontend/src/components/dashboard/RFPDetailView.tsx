'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { rfpApi } from '@/lib/api';
import type { RFPOpportunity } from '@/types';

const DOMAIN_COLORS: Record<string, string> = {
  AI: 'bg-purple-100 text-purple-800',
  'Cloud Computing': 'bg-blue-100 text-blue-800',
  Cybersecurity: 'bg-red-100 text-red-800',
  'Data Analytics': 'bg-green-100 text-green-800',
  GovTech: 'bg-yellow-100 text-yellow-800',
  'Digital Transformation': 'bg-indigo-100 text-indigo-800',
  Other: 'bg-gray-100 text-gray-600',
};

const REC_STYLES: Record<string, string> = {
  BID: 'bg-emerald-100 text-emerald-700 border-emerald-200',
  REVIEW: 'bg-amber-100 text-amber-700 border-amber-200',
  NO_BID: 'bg-red-100 text-red-700 border-red-200',
};

function ScoreGauge({ label, score }: { label: string; score?: number }) {
  const s = score ?? 0;
  const color = s >= 7.5 ? 'text-emerald-600' : s >= 5 ? 'text-amber-500' : 'text-red-500';
  return (
    <div className="text-center">
      <div className={`text-2xl font-bold ${color}`}>{s.toFixed(1)}</div>
      <div className="text-xs text-gray-500 mt-0.5">{label}</div>
    </div>
  );
}

export default function RFPDetailView({ rfpId }: { rfpId: string }) {
  const [rfp, setRfp] = useState<RFPOpportunity | null>(null);
  const [loading, setLoading] = useState(true);
  const [analyzing, setAnalyzing] = useState(false);
  const [generatingProposal, setGeneratingProposal] = useState(false);
  const [taskMessage, setTaskMessage] = useState('');
  const [activeTab, setActiveTab] = useState<'overview' | 'analysis' | 'documents' | 'proposals'>('overview');

  useEffect(() => {
    loadRFP();
  }, [rfpId]);

  async function loadRFP() {
    try {
      const data = await rfpApi.get(rfpId);
      setRfp(data);
    } catch (e) {
      console.error('Failed to load RFP:', e);
    } finally {
      setLoading(false);
    }
  }

  async function handleAnalyze() {
    if (!rfp) return;
    setAnalyzing(true);
    setTaskMessage('');
    try {
      const task = await rfpApi.analyze(rfp.id, false);
      setTaskMessage(`✅ Analysis queued. Task ID: ${task.task_id}`);
      setTimeout(loadRFP, 5000);
    } catch (e: unknown) {
      setTaskMessage(`❌ ${e instanceof Error ? e.message : 'Analysis failed'}`);
    } finally {
      setAnalyzing(false);
    }
  }

  async function handleGenerateProposal() {
    if (!rfp) return;
    setGeneratingProposal(true);
    setTaskMessage('');
    try {
      const task = await rfpApi.generateProposal(rfp.id);
      setTaskMessage(`✅ Proposal generation queued. Task ID: ${task.task_id}`);
      setTimeout(() => { setActiveTab('proposals'); loadRFP(); }, 8000);
    } catch (e: unknown) {
      setTaskMessage(`❌ ${e instanceof Error ? e.message : 'Proposal generation failed'}`);
    } finally {
      setGeneratingProposal(false);
    }
  }

  const formatValue = (v?: number) => {
    if (!v) return 'N/A';
    if (v >= 1_000_000) return `$${(v / 1_000_000).toFixed(1)}M`;
    return `$${v.toLocaleString()}`;
  };

  const formatDate = (d?: string) => {
    if (!d) return 'N/A';
    return new Date(d).toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' });
  };

  const daysUntil = (d?: string) => {
    if (!d) return null;
    const diff = Math.floor((new Date(d).getTime() - Date.now()) / 86400000);
    if (diff < 0) return 'Expired';
    return `${diff} days remaining`;
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="animate-spin text-4xl">⟳</div>
      </div>
    );
  }

  if (!rfp) {
    return (
      <div className="text-center py-16">
        <p className="text-gray-500">RFP not found.</p>
        <Link href="/rfps" className="text-blue-600 hover:underline mt-2 block">← Back to opportunities</Link>
      </div>
    );
  }

  const analysis = rfp.analysis;

  return (
    <div className="space-y-6">
      {/* Back link */}
      <Link href="/rfps" className="text-sm text-blue-600 hover:underline flex items-center gap-1">
        ← Back to opportunities
      </Link>

      {/* Header card */}
      <div className="bg-white rounded-xl border border-gray-200 p-6">
        <div className="flex items-start justify-between gap-4 flex-wrap">
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2 flex-wrap mb-2">
              <span className={`text-xs px-2 py-1 rounded-full ${
                rfp.status === 'ACTIVE' ? 'bg-green-100 text-green-700' : 'bg-gray-100 text-gray-600'
              }`}>
                {rfp.status}
              </span>
              <span className="text-xs px-2 py-1 rounded-full bg-blue-100 text-blue-700">
                {rfp.procurement_type}
              </span>
              {rfp.domain && (
                <span className={`text-xs px-2 py-1 rounded-full ${DOMAIN_COLORS[rfp.domain] || DOMAIN_COLORS.Other}`}>
                  {rfp.domain}
                </span>
              )}
              {rfp.recommendation && (
                <span className={`text-xs px-2 py-1 rounded-full border font-semibold ${REC_STYLES[rfp.recommendation]}`}>
                  {rfp.recommendation}
                </span>
              )}
            </div>
            <h1 className="text-2xl font-bold text-gray-900 leading-tight">{rfp.title}</h1>
            <p className="text-gray-500 mt-1">{rfp.agency}{rfp.sub_agency ? ` · ${rfp.sub_agency}` : ''}</p>
          </div>
          <div className="flex gap-2 flex-wrap">
            <button
              onClick={handleAnalyze}
              disabled={analyzing}
              className="flex items-center gap-2 bg-purple-600 hover:bg-purple-700 disabled:opacity-50 text-white px-4 py-2 rounded-lg text-sm font-medium transition-colors"
            >
              {analyzing ? '⟳ Analyzing...' : '🤖 Run AI Analysis'}
            </button>
            {rfp.ai_analyzed && (
              <button
                onClick={handleGenerateProposal}
                disabled={generatingProposal}
                className="flex items-center gap-2 bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white px-4 py-2 rounded-lg text-sm font-medium transition-colors"
              >
                {generatingProposal ? '⟳ Generating...' : '📝 Generate Proposal'}
              </button>
            )}
          </div>
        </div>

        {taskMessage && (
          <div className={`mt-4 p-3 rounded-lg text-sm ${
            taskMessage.startsWith('✅') ? 'bg-green-50 text-green-700' : 'bg-red-50 text-red-700'
          }`}>
            {taskMessage}
          </div>
        )}

        {/* Key metrics */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 mt-6 pt-6 border-t border-gray-100">
          <div>
            <div className="text-xs text-gray-500">Est. Value</div>
            <div className="font-semibold text-gray-800">{formatValue(rfp.estimated_value)}</div>
          </div>
          <div>
            <div className="text-xs text-gray-500">Deadline</div>
            <div className="font-semibold text-gray-800">{formatDate(rfp.submission_deadline)}</div>
            {rfp.submission_deadline && (
              <div className="text-xs text-gray-400">{daysUntil(rfp.submission_deadline)}</div>
            )}
          </div>
          <div>
            <div className="text-xs text-gray-500">NAICS Code</div>
            <div className="font-semibold text-gray-800">{rfp.naics_code || 'N/A'}</div>
          </div>
          <div>
            <div className="text-xs text-gray-500">Set-Aside</div>
            <div className="font-semibold text-gray-800">{rfp.set_aside_code || 'None'}</div>
          </div>
        </div>
      </div>

      {/* AI Score Summary */}
      {analysis && (
        <div className="bg-gradient-to-br from-purple-50 to-blue-50 rounded-xl border border-purple-200 p-6">
          <h2 className="font-semibold text-purple-800 mb-4 flex items-center gap-2">
            🤖 AI Scoring Summary
            <span className="text-xs bg-purple-100 px-2 py-0.5 rounded-full">{analysis.model_name}</span>
          </h2>
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-4">
            <ScoreGauge label="Overall" score={analysis.overall_relevance_score} />
            <ScoreGauge label="Service Alignment" score={analysis.service_alignment_score} />
            <ScoreGauge label="Compliance" score={analysis.compliance_score} />
            <ScoreGauge label="Value" score={analysis.value_score} />
            <ScoreGauge label="Deadline" score={analysis.deadline_score} />
          </div>
          {analysis.scoring_rationale && (
            <p className="mt-4 text-sm text-gray-700 bg-white/60 rounded-lg p-3">
              {analysis.scoring_rationale}
            </p>
          )}
        </div>
      )}

      {/* Tabs */}
      <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
        <div className="flex border-b border-gray-100">
          {(['overview', 'analysis', 'documents', 'proposals'] as const).map((tab) => (
            <button
              key={tab}
              onClick={() => setActiveTab(tab)}
              className={`px-5 py-3 text-sm font-medium capitalize transition-colors ${
                activeTab === tab
                  ? 'text-blue-600 border-b-2 border-blue-600 bg-blue-50/50'
                  : 'text-gray-500 hover:text-gray-700'
              }`}
            >
              {tab}
              {tab === 'analysis' && rfp.ai_analyzed && (
                <span className="ml-1 text-xs bg-purple-100 text-purple-700 px-1.5 py-0.5 rounded-full">AI</span>
              )}
            </button>
          ))}
        </div>

        <div className="p-6">
          {/* Overview Tab */}
          {activeTab === 'overview' && (
            <div className="space-y-4">
              {rfp.description && (
                <div>
                  <h3 className="font-medium text-gray-700 mb-2">Description</h3>
                  <p className="text-sm text-gray-600 leading-relaxed whitespace-pre-wrap">{rfp.description}</p>
                </div>
              )}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-sm">
                <div className="space-y-2">
                  <Row label="Source" value={rfp.source} />
                  <Row label="Opportunity ID" value={rfp.opportunity_id} />
                  <Row label="Published" value={formatDate(rfp.published_date)} />
                  <Row label="Place of Performance" value={rfp.place_of_performance || 'N/A'} />
                </div>
                <div className="space-y-2">
                  <Row label="PSC Code" value={rfp.psc_code || 'N/A'} />
                  <Row label="Contract Ceiling" value={formatValue(rfp.contract_ceiling)} />
                  <Row label="Contact" value={rfp.primary_contact_email || 'N/A'} />
                  <Row label="Documents Downloaded" value={rfp.documents_downloaded ? 'Yes' : 'No'} />
                </div>
              </div>
              {rfp.opportunity_url && (
                <a
                  href={rfp.opportunity_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-blue-600 hover:underline text-sm mt-2"
                >
                  View on source portal →
                </a>
              )}
            </div>
          )}

          {/* Analysis Tab */}
          {activeTab === 'analysis' && (
            <div className="space-y-5">
              {!analysis ? (
                <div className="text-center py-12 text-gray-400">
                  <div className="text-4xl mb-3">🤖</div>
                  <p>No AI analysis yet.</p>
                  <button onClick={handleAnalyze} className="mt-3 text-purple-600 hover:underline text-sm">
                    Run AI analysis →
                  </button>
                </div>
              ) : (
                <>
                  {analysis.contract_summary && (
                    <div>
                      <h3 className="font-medium text-gray-700 mb-2">Contract Summary</h3>
                      <p className="text-sm text-gray-600 bg-gray-50 p-3 rounded-lg">{analysis.contract_summary}</p>
                    </div>
                  )}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
                    <ListSection title="Technical Requirements" items={analysis.technical_requirements} color="blue" />
                    <ListSection title="Compliance Standards" items={analysis.compliance_standards} color="red" />
                    <ListSection title="Evaluation Criteria" items={analysis.evaluation_criteria} color="green" />
                    <ListSection title="Deliverables" items={analysis.deliverables} color="purple" />
                    <ListSection title="Key Strengths" items={analysis.key_strengths} color="emerald" />
                    <ListSection title="Key Risks" items={analysis.key_risks} color="amber" />
                  </div>
                </>
              )}
            </div>
          )}

          {/* Documents Tab */}
          {activeTab === 'documents' && (
            <div>
              {rfp.documents.length === 0 ? (
                <div className="text-center py-12 text-gray-400">
                  <div className="text-4xl mb-3">📄</div>
                  <p>No documents available.</p>
                </div>
              ) : (
                <div className="space-y-2">
                  {rfp.documents.map((doc) => (
                    <div key={doc.id} className="flex items-center justify-between p-3 bg-gray-50 rounded-lg">
                      <div>
                        <p className="text-sm font-medium text-gray-700">{doc.filename}</p>
                        <p className="text-xs text-gray-400">
                          {doc.file_size_bytes ? `${(doc.file_size_bytes / 1024).toFixed(0)} KB` : ''}{' '}
                          {doc.page_count ? `· ${doc.page_count} pages` : ''}
                          {doc.chunk_count ? ` · ${doc.chunk_count} chunks` : ''}
                        </p>
                      </div>
                      <div className="flex gap-2">
                        {doc.text_extracted && (
                          <span className="text-xs bg-green-100 text-green-700 px-2 py-1 rounded-full">extracted</span>
                        )}
                        {doc.downloaded && (
                          <span className="text-xs bg-blue-100 text-blue-700 px-2 py-1 rounded-full">downloaded</span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Proposals Tab */}
          {activeTab === 'proposals' && (
            <ProposalsTab rfpId={rfp.id} rfpAnalyzed={rfp.ai_analyzed} />
          )}
        </div>
      </div>
    </div>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex gap-2">
      <span className="text-gray-400 w-40 shrink-0">{label}:</span>
      <span className="text-gray-700 font-medium">{value}</span>
    </div>
  );
}

function ListSection({ title, items, color }: { title: string; items?: string[]; color: string }) {
  if (!items || items.length === 0) return null;
  return (
    <div>
      <h4 className="text-sm font-medium text-gray-700 mb-2">{title}</h4>
      <ul className="space-y-1">
        {items.map((item, i) => (
          <li key={i} className={`text-xs text-gray-600 flex items-start gap-2`}>
            <span className={`mt-0.5 shrink-0 w-1.5 h-1.5 rounded-full bg-${color}-400`} />
            {item}
          </li>
        ))}
      </ul>
    </div>
  );
}

function ProposalsTab({ rfpId, rfpAnalyzed }: { rfpId: string; rfpAnalyzed: boolean }) {
  const [proposals, setProposals] = useState<import('@/types').ProposalDraft[]>([]);
  const [selected, setSelected] = useState<import('@/types').ProposalDraft | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    rfpApi.getProposals(rfpId).then(setProposals).finally(() => setLoading(false));
  }, [rfpId]);

  if (loading) return <div className="text-center text-gray-400 py-8">Loading...</div>;

  if (proposals.length === 0) {
    return (
      <div className="text-center py-12 text-gray-400">
        <div className="text-4xl mb-3">📝</div>
        <p>{rfpAnalyzed ? 'No proposals yet. Use "Generate Proposal" above.' : 'Run AI analysis first, then generate a proposal.'}</p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex gap-2 flex-wrap">
        {proposals.map((p) => (
          <button
            key={p.id}
            onClick={() => setSelected(p)}
            className={`px-3 py-1.5 rounded-lg text-sm border transition-colors ${
              selected?.id === p.id
                ? 'bg-blue-600 text-white border-blue-600'
                : 'bg-white text-gray-700 border-gray-200 hover:bg-gray-50'
            }`}
          >
            v{p.version} — {p.status}
          </button>
        ))}
      </div>

      {selected && (
        <div className="space-y-4">
          <div className="flex items-center justify-between text-sm text-gray-500">
            <span>Generated in {selected.generation_duration_seconds?.toFixed(0)}s · {selected.word_count} words</span>
            <span className="px-2 py-0.5 bg-gray-100 rounded">{selected.model_name}</span>
          </div>
          {[
            { label: 'Executive Summary', content: selected.executive_summary },
            { label: 'Technical Approach', content: selected.technical_approach },
            { label: 'Compliance Statement', content: selected.compliance_statement },
            { label: 'Risk Mitigation', content: selected.risk_mitigation },
          ].map(({ label, content }) =>
            content ? (
              <div key={label}>
                <h4 className="font-medium text-gray-700 mb-2">{label}</h4>
                <div className="text-sm text-gray-600 bg-gray-50 p-4 rounded-lg whitespace-pre-wrap leading-relaxed">{content}</div>
              </div>
            ) : null
          )}
        </div>
      )}
    </div>
  );
}
