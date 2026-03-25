'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { rfpApi } from '@/lib/api';
import type { RFPOpportunitySummary, PaginatedResponse } from '@/types';

const DOMAIN_COLORS: Record<string, string> = {
  AI: 'bg-purple-100 text-purple-700',
  'Cloud Computing': 'bg-blue-100 text-blue-700',
  Cybersecurity: 'bg-red-100 text-red-700',
  'Data Analytics': 'bg-green-100 text-green-700',
  GovTech: 'bg-yellow-100 text-yellow-700',
  'Digital Transformation': 'bg-indigo-100 text-indigo-700',
  Other: 'bg-gray-100 text-gray-600',
};

const REC_STYLES: Record<string, string> = {
  BID: 'text-emerald-600',
  REVIEW: 'text-amber-600',
  NO_BID: 'text-red-500',
};

export default function RFPsPage() {
  const [data, setData] = useState<PaginatedResponse<RFPOpportunitySummary> | null>(null);
  const [loading, setLoading] = useState(true);
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState('ACTIVE');
  const [domain, setDomain] = useState('');
  const [sortBy, setSortBy] = useState('created_at');

  useEffect(() => { loadRFPs(); }, [page, status, domain, sortBy]);

  async function loadRFPs() {
    setLoading(true);
    try {
      const result = await rfpApi.list({
        page,
        size: 25,
        status: status || undefined,
        domain: domain || undefined,
        sort_by: sortBy,
        sort_order: 'desc',
      });
      setData(result);
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  }

  const formatValue = (v?: number) => {
    if (!v) return '—';
    if (v >= 1_000_000) return `$${(v / 1_000_000).toFixed(1)}M`;
    return `$${v.toLocaleString()}`;
  };

  const daysLeft = (d?: string) => {
    if (!d) return '—';
    const diff = Math.floor((new Date(d).getTime() - Date.now()) / 86400000);
    if (diff < 0) return <span className="text-red-400">expired</span>;
    if (diff <= 7) return <span className="text-red-500 font-medium">{diff}d</span>;
    if (diff <= 21) return <span className="text-amber-500">{diff}d</span>;
    return <span className="text-green-600">{diff}d</span>;
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-3xl font-bold text-gray-900">Opportunities</h1>
          <p className="text-gray-500 mt-1">
            {data ? `${data.total.toLocaleString()} total` : 'Loading...'}
          </p>
        </div>
      </div>

      {/* Filters */}
      <div className="bg-white rounded-xl border border-gray-200 p-4 flex flex-wrap gap-3">
        <select
          value={status}
          onChange={(e) => { setStatus(e.target.value); setPage(1); }}
          className="border border-gray-200 rounded-lg px-3 py-2 text-sm"
        >
          <option value="">All Statuses</option>
          <option value="ACTIVE">Active</option>
          <option value="EXPIRED">Expired</option>
          <option value="AWARDED">Awarded</option>
        </select>
        <select
          value={domain}
          onChange={(e) => { setDomain(e.target.value); setPage(1); }}
          className="border border-gray-200 rounded-lg px-3 py-2 text-sm"
        >
          <option value="">All Domains</option>
          {['AI', 'Cloud Computing', 'Cybersecurity', 'Data Analytics', 'GovTech', 'Digital Transformation'].map((d) => (
            <option key={d}>{d}</option>
          ))}
        </select>
        <select
          value={sortBy}
          onChange={(e) => setSortBy(e.target.value)}
          className="border border-gray-200 rounded-lg px-3 py-2 text-sm"
        >
          <option value="created_at">Recently Added</option>
          <option value="submission_deadline">Deadline (soonest)</option>
          <option value="relevance_score">AI Score (highest)</option>
          <option value="estimated_value">Value (highest)</option>
        </select>
      </div>

      {/* Table */}
      <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
        {loading ? (
          <div className="p-12 text-center text-gray-400">
            <div className="animate-spin text-3xl mb-2">⟳</div>
            Loading...
          </div>
        ) : !data || data.items.length === 0 ? (
          <div className="p-12 text-center text-gray-400">
            <div className="text-4xl mb-3">📭</div>
            <p>No opportunities found.</p>
            <Link href="/" className="text-blue-600 hover:underline text-sm mt-2 block">
              Go to dashboard to run crawlers →
            </Link>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-100 bg-gray-50">
                  <th className="text-left px-4 py-3 font-medium text-gray-500">Title / Agency</th>
                  <th className="text-left px-4 py-3 font-medium text-gray-500">Domain</th>
                  <th className="text-left px-4 py-3 font-medium text-gray-500">Type</th>
                  <th className="text-left px-4 py-3 font-medium text-gray-500">Value</th>
                  <th className="text-left px-4 py-3 font-medium text-gray-500">Deadline</th>
                  <th className="text-left px-4 py-3 font-medium text-gray-500">AI Score</th>
                  <th className="text-left px-4 py-3 font-medium text-gray-500">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-50">
                {data.items.map((rfp) => (
                  <tr key={rfp.id} className="hover:bg-blue-50/30 transition-colors">
                    <td className="px-4 py-3">
                      <Link href={`/rfps/${rfp.id}`} className="block">
                        <div className="font-medium text-gray-800 hover:text-blue-600 line-clamp-1 max-w-sm">
                          {rfp.title}
                        </div>
                        <div className="text-xs text-gray-400 mt-0.5 truncate max-w-sm">{rfp.agency}</div>
                      </Link>
                    </td>
                    <td className="px-4 py-3">
                      {rfp.domain ? (
                        <span className={`text-xs px-2 py-0.5 rounded-full ${DOMAIN_COLORS[rfp.domain] || DOMAIN_COLORS.Other}`}>
                          {rfp.domain}
                        </span>
                      ) : <span className="text-gray-300">—</span>}
                    </td>
                    <td className="px-4 py-3 text-gray-600">{rfp.procurement_type}</td>
                    <td className="px-4 py-3 text-gray-600 font-medium">{formatValue(rfp.estimated_value)}</td>
                    <td className="px-4 py-3">{daysLeft(rfp.submission_deadline)}</td>
                    <td className="px-4 py-3">
                      {rfp.ai_analyzed && rfp.relevance_score != null ? (
                        <div>
                          <span className={`font-semibold ${REC_STYLES[rfp.recommendation || ''] || 'text-gray-600'}`}>
                            {rfp.relevance_score.toFixed(1)}
                          </span>
                          <span className="text-gray-300"> / 10</span>
                        </div>
                      ) : (
                        <span className="text-gray-300 text-xs">pending</span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <span className={`text-xs px-2 py-1 rounded-full ${
                        rfp.status === 'ACTIVE' ? 'bg-green-100 text-green-700' : 'bg-gray-100 text-gray-500'
                      }`}>
                        {rfp.status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination */}
        {data && data.pages > 1 && (
          <div className="flex items-center justify-between px-4 py-3 border-t border-gray-100">
            <span className="text-sm text-gray-500">
              Showing {(page - 1) * 25 + 1}–{Math.min(page * 25, data.total)} of {data.total}
            </span>
            <div className="flex gap-2">
              <button
                onClick={() => setPage(p => Math.max(1, p - 1))}
                disabled={page <= 1}
                className="px-3 py-1.5 text-sm border border-gray-200 rounded disabled:opacity-40 hover:bg-gray-50"
              >
                ← Prev
              </button>
              <button
                onClick={() => setPage(p => Math.min(data.pages, p + 1))}
                disabled={page >= data.pages}
                className="px-3 py-1.5 text-sm border border-gray-200 rounded disabled:opacity-40 hover:bg-gray-50"
              >
                Next →
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
