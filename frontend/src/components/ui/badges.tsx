'use client';
/**
 * Score Badge — displays AI relevance score with color coding.
 */

import { cn, getScoreBg, getScoreColor, formatScore } from '../../lib/utils';

interface ScoreBadgeProps {
  score: number | null | undefined;
  size?: 'sm' | 'md' | 'lg';
  showBar?: boolean;
}

export function ScoreBadge({ score, size = 'md', showBar = false }: ScoreBadgeProps) {
  const bgClass = getScoreBg(score);
  const sizeClass = {
    sm: 'text-xs px-1.5 py-0.5',
    md: 'text-sm px-2.5 py-1',
    lg: 'text-base px-3 py-1.5 font-bold',
  }[size];

  return (
    <div className="flex items-center gap-2">
      <span className={cn('inline-flex items-center rounded-full font-semibold', bgClass, sizeClass)}>
        {score != null ? score.toFixed(1) : '—'}
      </span>
      {showBar && score != null && (
        <div className="w-24 bg-gray-200 rounded-full h-1.5">
          <div
            className={cn('h-1.5 rounded-full transition-all', {
              'bg-green-500': score >= 7.5,
              'bg-yellow-500': score >= 5 && score < 7.5,
              'bg-red-500': score < 5,
            })}
            style={{ width: `${(score / 10) * 100}%` }}
          />
        </div>
      )}
    </div>
  );
}

/**
 * Recommendation Badge — BID / REVIEW / NO_BID
 */
interface RecommendationBadgeProps {
  recommendation: string | null | undefined;
}

export function RecommendationBadge({ recommendation }: RecommendationBadgeProps) {
  const styles = {
    BID: 'bg-green-100 text-green-800 border-green-200',
    REVIEW: 'bg-yellow-100 text-yellow-800 border-yellow-200',
    NO_BID: 'bg-red-100 text-red-700 border-red-200',
  };
  const labels = { BID: '✓ BID', REVIEW: '◎ REVIEW', NO_BID: '✗ NO BID' };
  const key = recommendation as keyof typeof styles;

  return (
    <span
      className={cn(
        'inline-flex items-center text-xs font-bold px-2.5 py-1 rounded-full border',
        styles[key] || 'bg-gray-100 text-gray-600 border-gray-200'
      )}
    >
      {labels[key] || 'PENDING'}
    </span>
  );
}

/**
 * Status Badge
 */
export function StatusBadge({ status }: { status: string }) {
  const styles: Record<string, string> = {
    ACTIVE: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    EXPIRED: 'bg-gray-100 text-gray-500 border-gray-200',
    AWARDED: 'bg-blue-100 text-blue-700 border-blue-200',
    CANCELLED: 'bg-red-50 text-red-600 border-red-200',
  };
  return (
    <span
      className={cn(
        'inline-flex items-center text-xs font-medium px-2 py-0.5 rounded-full border',
        styles[status] || 'bg-gray-100 text-gray-600 border-gray-200'
      )}
    >
      {status === 'ACTIVE' && <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 mr-1.5 animate-pulse" />}
      {status}
    </span>
  );
}

/**
 * Domain Badge
 */
export function DomainBadge({ domain }: { domain: string | null | undefined }) {
  const colors: Record<string, string> = {
    'AI': 'bg-purple-100 text-purple-800',
    'Cloud Computing': 'bg-blue-100 text-blue-800',
    'Cybersecurity': 'bg-red-100 text-red-800',
    'Data Analytics': 'bg-indigo-100 text-indigo-800',
    'GovTech': 'bg-teal-100 text-teal-800',
    'Digital Transformation': 'bg-orange-100 text-orange-800',
    'IT Services': 'bg-sky-100 text-sky-800',
  };
  if (!domain) return null;
  return (
    <span className={cn('text-xs font-medium px-2 py-0.5 rounded', colors[domain] || 'bg-gray-100 text-gray-600')}>
      {domain}
    </span>
  );
}
