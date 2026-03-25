/**
 * Utility helper functions.
 */

import { clsx, type ClassValue } from 'clsx';
import { twMerge } from 'tailwind-merge';
import { format, formatDistanceToNow, isAfter, parseISO } from 'date-fns';

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatDate(dateStr: string | null | undefined): string {
  if (!dateStr) return '—';
  try {
    return format(parseISO(dateStr), 'MMM d, yyyy');
  } catch {
    return dateStr;
  }
}

export function formatDateRelative(dateStr: string | null | undefined): string {
  if (!dateStr) return '—';
  try {
    return formatDistanceToNow(parseISO(dateStr), { addSuffix: true });
  } catch {
    return dateStr;
  }
}

export function isDeadlineSoon(dateStr: string | null | undefined): boolean {
  if (!dateStr) return false;
  try {
    const deadline = parseISO(dateStr);
    const soon = new Date();
    soon.setDate(soon.getDate() + 14);
    return isAfter(soon, deadline) && isAfter(deadline, new Date());
  } catch {
    return false;
  }
}

export function isDeadlinePassed(dateStr: string | null | undefined): boolean {
  if (!dateStr) return false;
  try {
    return isAfter(new Date(), parseISO(dateStr));
  } catch {
    return false;
  }
}

export function formatCurrency(value: number | null | undefined): string {
  if (value == null) return '—';
  if (value >= 1_000_000_000) return `$${(value / 1_000_000_000).toFixed(1)}B`;
  if (value >= 1_000_000) return `$${(value / 1_000_000).toFixed(1)}M`;
  if (value >= 1_000) return `$${(value / 1_000).toFixed(0)}K`;
  return `$${value.toFixed(0)}`;
}

export function formatScore(score: number | null | undefined): string {
  if (score == null) return '—';
  return score.toFixed(1);
}

export function getScoreColor(score: number | null | undefined): string {
  if (score == null) return 'text-gray-400';
  if (score >= 7.5) return 'text-green-600';
  if (score >= 5.0) return 'text-yellow-600';
  return 'text-red-500';
}

export function getScoreBg(score: number | null | undefined): string {
  if (score == null) return 'bg-gray-100 text-gray-500';
  if (score >= 7.5) return 'bg-green-100 text-green-800';
  if (score >= 5.0) return 'bg-yellow-100 text-yellow-800';
  return 'bg-red-100 text-red-700';
}

export function getRecommendationStyle(rec: string | null | undefined): {
  bg: string;
  text: string;
  label: string;
} {
  switch (rec) {
    case 'BID':
      return { bg: 'bg-green-100', text: 'text-green-800', label: 'BID' };
    case 'REVIEW':
      return { bg: 'bg-yellow-100', text: 'text-yellow-800', label: 'REVIEW' };
    case 'NO_BID':
      return { bg: 'bg-red-100', text: 'text-red-700', label: 'NO BID' };
    default:
      return { bg: 'bg-gray-100', text: 'text-gray-600', label: 'PENDING' };
  }
}

export function getStatusStyle(status: string): {
  bg: string;
  text: string;
} {
  switch (status) {
    case 'ACTIVE':
      return { bg: 'bg-green-100', text: 'text-green-800' };
    case 'EXPIRED':
      return { bg: 'bg-gray-100', text: 'text-gray-600' };
    case 'AWARDED':
      return { bg: 'bg-blue-100', text: 'text-blue-800' };
    case 'CANCELLED':
      return { bg: 'bg-red-100', text: 'text-red-700' };
    default:
      return { bg: 'bg-gray-100', text: 'text-gray-600' };
  }
}

export function getDomainColor(domain: string | null | undefined): string {
  const colors: Record<string, string> = {
    'AI': 'bg-purple-100 text-purple-800',
    'Cloud Computing': 'bg-blue-100 text-blue-800',
    'Cybersecurity': 'bg-red-100 text-red-800',
    'Data Analytics': 'bg-indigo-100 text-indigo-800',
    'GovTech': 'bg-teal-100 text-teal-800',
    'Digital Transformation': 'bg-orange-100 text-orange-800',
    'IT Services': 'bg-sky-100 text-sky-800',
    'Infrastructure': 'bg-stone-100 text-stone-800',
    'Professional Services': 'bg-amber-100 text-amber-800',
  };
  return colors[domain || ''] || 'bg-gray-100 text-gray-600';
}

export function truncate(text: string | null | undefined, maxLen: number = 120): string {
  if (!text) return '';
  return text.length > maxLen ? text.slice(0, maxLen) + '...' : text;
}
