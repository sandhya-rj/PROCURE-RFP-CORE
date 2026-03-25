'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { proposalApi } from '@/lib/api';
import type { ProposalDraft } from '@/types';

const STATUS_STYLES: Record<string, string> = {
  DRAFT: 'bg-gray-100 text-gray-600',
  IN_REVIEW: 'bg-blue-100 text-blue-700',
  APPROVED: 'bg-emerald-100 text-emerald-700',
  SUBMITTED: 'bg-purple-100 text-purple-700',
  WON: 'bg-green-100 text-green-700',
  LOST: 'bg-red-100 text-red-600',
  WITHDRAWN: 'bg-gray-100 text-gray-400',
};

const SECTIONS = [
  { key: 'executive_summary', label: 'Executive Summary', icon: '📄' },
  { key: 'technical_approach', label: 'Technical Approach', icon: '🔧' },
  { key: 'compliance_statement', label: 'Compliance Statement', icon: '🛡️' },
  { key: 'risk_mitigation', label: 'Risk Mitigation', icon: '⚠️' },
] as const;

export default function ProposalsPage() {
  const [proposals, setProposals] = useState<ProposalDraft[]>([]);
  const [selected, setSelected] = useState<ProposalDraft | null>(null);
  const [loading, setLoading] = useState(true);
  const [activeSection, setActiveSection] = useState<string>('executive_summary');

  useEffect(() => {
    proposalApi.list().then(setProposals).finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    if (proposals.length > 0 && !selected) setSelected(proposals[0]);
  }, [proposals]);

  const formatDate = (d?: string) => d ? new Date(d).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : '';

  const exportMarkdown = (p: ProposalDraft) => {
    const lines = [
      `# Proposal Draft — v${p.version}`,
      `**Status**: ${p.status}`,
      `**Generated**: ${formatDate(p.created_at)} | **Model**: ${p.model_name || 'N/A'} | **Words**: ${p.word_count}`,
      '',
      '## Executive Summary',
      p.executive_summary || '_Not generated_',
      '',
      '## Technical Approach',
      p.technical_approach || '_Not generated_',
      '',
      '## Compliance Statement',
      p.compliance_statement || '_Not generated_',
      '',
      '## Risk Mitigation',
      p.risk_mitigation || '_Not generated_',
    ];
    const blob = new Blob([lines.join('\n')], { type: 'text/markdown' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `proposal-${p.id.slice(0, 8)}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64 text-gray-400">
        <div className="animate-spin text-3xl">⟳</div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold text-gray-900">Proposal Drafts</h1>
        <p className="text-gray-500 mt-1">AI-generated proposal sections for review and editing</p>
      </div>

      {proposals.length === 0 ? (
        <div className="bg-white rounded-xl border border-gray-200 p-16 text-center text-gray-400">
          <div className="text-5xl mb-4">📝</div>
          <p className="text-lg font-medium">No proposals yet</p>
          <p className="text-sm mt-1">Navigate to an opportunity and click "Generate Proposal" after running AI analysis.</p>
          <Link href="/rfps" className="text-blue-600 hover:underline text-sm mt-3 block">
            Browse opportunities →
          </Link>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">
          {/* Proposal List */}
          <div className="lg:col-span-1 space-y-2">
            <h2 className="text-xs font-semibold text-gray-500 uppercase tracking-wider px-1">Drafts ({proposals.length})</h2>
            {proposals.map((p) => (
              <button
                key={p.id}
                onClick={() => { setSelected(p); setActiveSection('executive_summary'); }}
                className={`w-full text-left p-4 rounded-xl border transition-all ${
                  selected?.id === p.id
                    ? 'border-blue-200 bg-blue-50 shadow-sm'
                    : 'border-gray-200 bg-white hover:border-gray-300'
                }`}
              >
                <div className="font-medium text-gray-700 text-sm line-clamp-2">v{p.version}</div>
                <div className="text-xs text-gray-400 mt-1">{formatDate(p.created_at)}</div>
                <div className="flex items-center gap-2 mt-2">
                  <span className={`text-xs px-2 py-0.5 rounded-full ${STATUS_STYLES[p.status] || STATUS_STYLES.DRAFT}`}>
                    {p.status}
                  </span>
                  <span className="text-xs text-gray-400">{p.word_count}w</span>
                </div>
              </button>
            ))}
          </div>

          {/* Proposal Content */}
          <div className="lg:col-span-3">
            {selected ? (
              <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
                {/* Header */}
                <div className="px-6 py-5 border-b border-gray-100 flex items-start justify-between gap-4">
                  <div>
                    <h2 className="font-semibold text-gray-800">
                      Proposal v{selected.version}
                    </h2>
                    <div className="flex items-center gap-3 mt-1">
                      <span className={`text-xs px-2 py-0.5 rounded-full ${STATUS_STYLES[selected.status]}`}>
                        {selected.status}
                      </span>
                      <span className="text-xs text-gray-400">{selected.word_count} words</span>
                      <span className="text-xs text-gray-400">Model: {selected.model_name}</span>
                      <span className="text-xs text-gray-400">
                        {selected.generation_duration_seconds?.toFixed(0)}s generation
                      </span>
                    </div>
                  </div>
                  <div className="flex gap-2">
                    <Link
                      href={`/rfps/${selected.opportunity_id}`}
                      className="text-xs px-3 py-1.5 border border-gray-200 rounded-lg text-gray-600 hover:bg-gray-50 transition-colors"
                    >
                      View RFP →
                    </Link>
                    <button
                      onClick={() => exportMarkdown(selected)}
                      className="text-xs px-3 py-1.5 bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition-colors"
                    >
                      Export .md
                    </button>
                  </div>
                </div>

                {/* Section Tabs */}
                <div className="flex border-b border-gray-100 bg-gray-50">
                  {SECTIONS.map(({ key, label, icon }) => (
                    <button
                      key={key}
                      onClick={() => setActiveSection(key)}
                      className={`flex items-center gap-1.5 px-4 py-3 text-xs font-medium transition-colors ${
                        activeSection === key
                          ? 'text-blue-600 border-b-2 border-blue-600 bg-white'
                          : 'text-gray-500 hover:text-gray-700'
                      }`}
                    >
                      <span>{icon}</span>
                      {label}
                    </button>
                  ))}
                  {selected.implementation_timeline && (
                    <button
                      onClick={() => setActiveSection('timeline')}
                      className={`flex items-center gap-1.5 px-4 py-3 text-xs font-medium transition-colors ${
                        activeSection === 'timeline'
                          ? 'text-blue-600 border-b-2 border-blue-600 bg-white'
                          : 'text-gray-500 hover:text-gray-700'
                      }`}
                    >
                      📅 Timeline
                    </button>
                  )}
                  {selected.cost_structure_template && (
                    <button
                      onClick={() => setActiveSection('cost')}
                      className={`flex items-center gap-1.5 px-4 py-3 text-xs font-medium transition-colors ${
                        activeSection === 'cost'
                          ? 'text-blue-600 border-b-2 border-blue-600 bg-white'
                          : 'text-gray-500 hover:text-gray-700'
                      }`}
                    >
                      💰 Cost
                    </button>
                  )}
                </div>

                {/* Section Content */}
                <div className="p-6">
                  {SECTIONS.map(({ key, label }) =>
                    activeSection === key ? (
                      <ProposalSection
                        key={key}
                        label={label}
                        content={(selected as Record<string, unknown>)[key] as string | undefined}
                      />
                    ) : null
                  )}

                  {activeSection === 'timeline' && selected.implementation_timeline && (
                    <div className="space-y-4">
                      {selected.implementation_timeline.map((phase, i) => (
                        <div key={i} className="border border-gray-100 rounded-lg p-4">
                          <div className="flex items-center justify-between mb-2">
                            <h4 className="font-medium text-gray-700">{phase.phase}</h4>
                            <span className="text-xs bg-blue-100 text-blue-700 px-2 py-0.5 rounded-full">
                              {phase.duration}
                            </span>
                          </div>
                          <div className="grid grid-cols-2 gap-3 text-sm">
                            <div>
                              <p className="text-xs font-medium text-gray-500 mb-1">Deliverables</p>
                              <ul className="space-y-0.5">
                                {phase.deliverables?.map((d, j) => (
                                  <li key={j} className="text-xs text-gray-600 flex items-start gap-1">
                                    <span className="text-gray-300 mt-0.5">•</span>{d}
                                  </li>
                                ))}
                              </ul>
                            </div>
                            <div>
                              <p className="text-xs font-medium text-gray-500 mb-1">Milestones</p>
                              <ul className="space-y-0.5">
                                {phase.milestones?.map((m, j) => (
                                  <li key={j} className="text-xs text-gray-600 flex items-start gap-1">
                                    <span className="text-emerald-400 mt-0.5">✓</span>{m}
                                  </li>
                                ))}
                              </ul>
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}

                  {activeSection === 'cost' && selected.cost_structure_template && (
                    <div className="space-y-4">
                      <div className="bg-blue-50 rounded-lg p-4">
                        <p className="text-sm font-medium text-blue-800">Pricing Approach</p>
                        <p className="text-sm text-blue-700 mt-1">{selected.cost_structure_template.pricing_approach}</p>
                      </div>
                      <div className="overflow-x-auto">
                        <table className="w-full text-sm">
                          <thead>
                            <tr className="bg-gray-50 border-b border-gray-200">
                              <th className="text-left px-3 py-2 text-xs font-medium text-gray-500">Category</th>
                              <th className="text-left px-3 py-2 text-xs font-medium text-gray-500">Description</th>
                              <th className="text-left px-3 py-2 text-xs font-medium text-gray-500">Unit</th>
                              <th className="text-left px-3 py-2 text-xs font-medium text-gray-500">Est. Range</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-gray-100">
                            {selected.cost_structure_template.categories?.map((cat, i) => (
                              <tr key={i}>
                                <td className="px-3 py-2 font-medium text-gray-700">{cat.category}</td>
                                <td className="px-3 py-2 text-gray-500 text-xs">{cat.description}</td>
                                <td className="px-3 py-2 text-gray-600">{cat.unit}</td>
                                <td className="px-3 py-2 text-gray-700 font-medium">{cat.estimated_range}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                      {selected.cost_structure_template.total_estimated_range && (
                        <div className="bg-emerald-50 rounded-lg p-3 text-sm">
                          <span className="font-semibold text-emerald-800">Total Estimated Range: </span>
                          <span className="text-emerald-700">{selected.cost_structure_template.total_estimated_range}</span>
                        </div>
                      )}
                      {selected.cost_structure_template.notes && (
                        <p className="text-xs text-gray-500">{selected.cost_structure_template.notes}</p>
                      )}
                    </div>
                  )}
                </div>
              </div>
            ) : null}
          </div>
        </div>
      )}
    </div>
  );
}

function ProposalSection({ label, content }: { label: string; content?: string }) {
  if (!content) {
    return (
      <div className="text-center py-8 text-gray-400">
        <p>No content for {label}</p>
      </div>
    );
  }
  return (
    <div>
      <h3 className="font-semibold text-gray-700 mb-4 text-lg">{label}</h3>
      <div className="prose prose-sm max-w-none text-gray-600 leading-relaxed whitespace-pre-wrap bg-gray-50 p-5 rounded-lg">
        {content}
      </div>
    </div>
  );
}
