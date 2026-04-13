'use client';

import { useState, useCallback } from 'react';
import Link from 'next/link';
import { searchApi } from '@/lib/api';
import type { SearchResult, SearchResultItem } from '@/types';

const DOMAINS = ['AI', 'Cloud Computing', 'Cybersecurity', 'Data Analytics', 'GovTech', 'Digital Transformation', 'IT Services', 'Other'];
const STATUSES = ['ACTIVE', 'EXPIRED', 'AWARDED', 'CANCELLED'];
const TYPES = ['RFP', 'RFQ', 'RFI', 'IDIQ', 'BPA', 'GRANT'];

const DOMAIN_COLORS: Record<string, string> = {
  AI: 'bg-purple-100 text-purple-700',
  'Cloud Computing': 'bg-blue-100 text-blue-700',
  Cybersecurity: 'bg-red-100 text-red-700',
  'Data Analytics': 'bg-green-100 text-green-700',
  GovTech: 'bg-yellow-100 text-yellow-700',
  Other: 'bg-gray-100 text-gray-600',
};

export default function SearchInterface() {
  const [query, setQuery] = useState('');
  const [domain, setDomain] = useState('');
  const [status, setStatus] = useState('ACTIVE');
  const [type, setType] = useState('');
  const [minScore, setMinScore] = useState('');
  const [results, setResults] = useState<SearchResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [page, setPage] = useState(1);
  const [error, setError] = useState('');

  const doSearch = useCallback(async (p = 1) => {
    setLoading(true);
    setError('');
    try {
      const data = await searchApi.search({
        q: query,
        domain: domain || undefined,
        status: status || undefined,
        procurement_type: type || undefined,
        min_score: minScore ? parseFloat(minScore) : undefined,
        page: p,
        size: 20,
      });
      setResults(data);
      setPage(p);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Search failed');
    } finally {
      setLoading(false);
    }
  }, [query, domain, status, type, minScore]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    doSearch(1);
  };

  const formatValue = (v?: number | null) => {
    if (!v) return null;
    if (v >= 1_000_000) return `$${(v / 1_000_000).toFixed(1)}M`;
    return `$${v.toLocaleString()}`;
  };

  const daysLeft = (d?: string | null) => {
    if (!d) return null;
    const diff = Math.floor((new Date(d).getTime() - Date.now()) / 86400000);
    if (diff < 0) return null;
    return `${diff}d left`;
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold text-gray-900">Search Opportunities</h1>
        <p className="text-gray-500 mt-1">Full-text search powered by Elasticsearch</p>
      </div>

      {/* Search Form */}
      <form onSubmit={handleSubmit} className="bg-white rounded-xl border border-gray-200 p-6">
        <div className="flex gap-3 mb-4">
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="e.g. healthcare SaaS modernization, HR platform services, document workflow automation"
            className="flex-1 border border-gray-300 rounded-lg px-4 py-3 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent"
          />
          <button
            type="submit"
            disabled={loading}
            className="bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white px-6 py-3 rounded-lg font-medium transition-colors"
          >
            {loading ? '⟳' : '🔍 Search'}
          </button>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          <select
            value={domain}
            onChange={(e) => setDomain(e.target.value)}
            className="border border-gray-200 rounded-lg px-3 py-2 text-sm text-gray-700 focus:outline-none focus:ring-2 focus:ring-blue-500"
          >
            <option value="">All Domains</option>
            {DOMAINS.map((d) => <option key={d} value={d}>{d}</option>)}
          </select>

          <select
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            className="border border-gray-200 rounded-lg px-3 py-2 text-sm text-gray-700 focus:outline-none focus:ring-2 focus:ring-blue-500"
          >
            <option value="">All Statuses</option>
            {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>

          <select
            value={type}
            onChange={(e) => setType(e.target.value)}
            className="border border-gray-200 rounded-lg px-3 py-2 text-sm text-gray-700 focus:outline-none focus:ring-2 focus:ring-blue-500"
          >
            <option value="">All Types</option>
            {TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
          </select>

          <input
            type="number"
            value={minScore}
            onChange={(e) => setMinScore(e.target.value)}
            placeholder="Min score (0-10)"
            min={0}
            max={10}
            step={0.5}
            className="border border-gray-200 rounded-lg px-3 py-2 text-sm text-gray-700 focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
        </div>

        {/* Quick search examples */}
        <div className="flex flex-wrap gap-2 mt-3">
          <span className="text-xs text-gray-400">Try:</span>
          {['Healthcare SaaS platform', 'HR technology modernization', 'ERP workflow integration', 'Document management system'].map((q) => (
            <button
              key={q}
              type="button"
              onClick={() => { setQuery(q); }}
              className="text-xs text-blue-600 hover:underline"
            >
              {q}
            </button>
          ))}
        </div>
      </form>

      {error && (
        <div className="bg-red-50 border border-red-200 text-red-700 rounded-lg p-4 text-sm">{error}</div>
      )}

      {/* Results */}
      {results && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <p className="text-sm text-gray-600">
              <span className="font-semibold">{results.total.toLocaleString()}</span> results
              {query && <> for "<em>{query}</em>"</>}
            </p>
            <p className="text-sm text-gray-400">Page {results.page} of {results.pages}</p>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-4 gap-4">
            {/* Facets Sidebar */}
            {results.facets && (
              <div className="lg:col-span-1 space-y-4">
                <FacetSection
                  title="Domains"
                  facets={results.facets.domains}
                  selected={domain}
                  onSelect={setDomain}
                />
                <FacetSection
                  title="Agencies"
                  facets={results.facets.agencies}
                  selected=""
                  onSelect={() => {}}
                />
                <FacetSection
                  title="Types"
                  facets={results.facets.procurement_types}
                  selected={type}
                  onSelect={setType}
                />
              </div>
            )}

            {/* Results List */}
            <div className="lg:col-span-3 space-y-3">
              {results.items.length === 0 ? (
                <div className="bg-white rounded-xl border border-gray-200 p-12 text-center text-gray-400">
                  <div className="text-4xl mb-3">🔍</div>
                  <p>No results found. Try broadening your search.</p>
                </div>
              ) : (
                results.items.map((item) => (
                  <SearchResultCard key={item.id} item={item} formatValue={formatValue} daysLeft={daysLeft} />
                ))
              )}

              {/* Pagination */}
              {results.pages > 1 && (
                <div className="flex items-center justify-center gap-2 pt-4">
                  <button
                    onClick={() => doSearch(page - 1)}
                    disabled={page <= 1}
                    className="px-3 py-1.5 rounded border border-gray-200 text-sm disabled:opacity-40 hover:bg-gray-50"
                  >
                    ← Prev
                  </button>
                  <span className="text-sm text-gray-600">Page {page} / {results.pages}</span>
                  <button
                    onClick={() => doSearch(page + 1)}
                    disabled={page >= results.pages}
                    className="px-3 py-1.5 rounded border border-gray-200 text-sm disabled:opacity-40 hover:bg-gray-50"
                  >
                    Next →
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function SearchResultCard({
  item,
  formatValue,
  daysLeft,
}: {
  item: SearchResultItem;
  formatValue: (v?: number | null) => string | null;
  daysLeft: (d?: string | null) => string | null;
}) {
  const highlights = item._highlights as Record<string, string[]> | undefined;
  const domain = item.domain as string | undefined;
  const recommendation = typeof item.recommendation === 'string' ? item.recommendation : '';
  const procurementType = typeof item.procurement_type === 'string' ? item.procurement_type : '';
  const status = typeof item.status === 'string' ? item.status : '';

  return (
    <Link href={`/rfps/${item.id}`} className="block bg-white rounded-xl border border-gray-200 p-5 hover:border-blue-200 hover:shadow-sm transition-all">
      <div className="flex items-start justify-between gap-3 mb-2">
        <div className="flex-1 min-w-0">
          <h3 className="font-semibold text-gray-800 line-clamp-2">
            {highlights?.title ? (
              <span dangerouslySetInnerHTML={{ __html: highlights.title[0] }} />
            ) : (
              item.title as string
            )}
          </h3>
          <p className="text-sm text-gray-500 mt-0.5">{item.agency as string}</p>
        </div>
        <div className="flex flex-col items-end gap-1 shrink-0">
          {item.relevance_score != null && (
            <span className={`text-xs px-2 py-0.5 rounded-full font-semibold ${
              (item.relevance_score as number) >= 7.5 ? 'bg-emerald-100 text-emerald-700' :
              (item.relevance_score as number) >= 5 ? 'bg-amber-100 text-amber-700' : 'bg-red-100 text-red-600'
            }`}>
              {(item.relevance_score as number).toFixed(1)} / 10
            </span>
          )}
          {recommendation && (
            <span className="text-xs text-gray-500">{recommendation}</span>
          )}
        </div>
      </div>

      {(highlights?.description || highlights?.contract_summary) && (
        <div
          className="text-xs text-gray-500 mt-2 line-clamp-2 [&_mark]:bg-yellow-100 [&_mark]:text-gray-800"
          dangerouslySetInnerHTML={{
            __html: (highlights?.description?.[0] || highlights?.contract_summary?.[0] || '')
          }}
        />
      )}

      <div className="flex flex-wrap gap-2 mt-3">
        {domain && (
          <span className={`text-xs px-2 py-0.5 rounded-full ${DOMAIN_COLORS[domain] || DOMAIN_COLORS.Other}`}>
            {domain}
          </span>
        )}
        {procurementType && (
          <span className="text-xs px-2 py-0.5 rounded-full bg-blue-50 text-blue-600">
            {procurementType}
          </span>
        )}
        {status && (
          <span className={`text-xs px-2 py-0.5 rounded-full ${
            status === 'ACTIVE' ? 'bg-green-50 text-green-600' : 'bg-gray-100 text-gray-500'
          }`}>
            {status}
          </span>
        )}
        {item.estimated_value != null && (
          <span className="text-xs text-gray-400">{formatValue(item.estimated_value as number)}</span>
        )}
        {item.submission_deadline && (
          <span className="text-xs text-gray-400 ml-auto">
            ⏰ {daysLeft(item.submission_deadline as string)}
          </span>
        )}
      </div>
    </Link>
  );
}

function FacetSection({
  title,
  facets,
  selected,
  onSelect,
}: {
  title: string;
  facets: Record<string, number>;
  selected: string;
  onSelect: (v: string) => void;
}) {
  const entries = Object.entries(facets).sort((a, b) => b[1] - a[1]).slice(0, 8);
  if (entries.length === 0) return null;

  return (
    <div className="bg-white rounded-xl border border-gray-200 p-4">
      <h3 className="text-xs font-semibold text-gray-500 uppercase tracking-wider mb-3">{title}</h3>
      <div className="space-y-1.5">
        {entries.map(([key, count]) => (
          <button
            key={key}
            onClick={() => onSelect(selected === key ? '' : key)}
            className={`w-full flex items-center justify-between text-sm rounded px-2 py-1 transition-colors ${
              selected === key ? 'bg-blue-100 text-blue-700 font-medium' : 'text-gray-600 hover:bg-gray-50'
            }`}
          >
            <span className="truncate">{key}</span>
            <span className="text-xs text-gray-400 ml-2 shrink-0">{count}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
