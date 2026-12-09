import { en } from '../../shared/i18n/en';
import type { Lang } from '../../shared/i18n/I18nContext';
import { zhTW, type I18nMessages } from '../../shared/i18n/zh-TW';
import type {
  ResearchGraphResult,
  ResearchJobDetail,
  ResearchRole,
  ResearchRoleResult,
} from '../../shared/transport/research';

export function researchMessages(lang: Lang): I18nMessages['research'] {
  return lang === 'en' ? en.research : zhTW.research;
}

/** Look up a server token without inheriting object properties. */
export function messageFor(messages: Record<string, string>, key: string): string | undefined {
  return Object.hasOwn(messages, key) ? messages[key] : undefined;
}

export function qualityText(code: string, lang: Lang = 'zh-TW'): string {
  return messageFor(researchMessages(lang).quality, code) ?? code;
}

export function roleDescription(role: ResearchRole, lang: Lang = 'zh-TW'): string {
  return researchMessages(lang).roleDescription[role];
}

export function failureText(detail: ResearchJobDetail, lang: Lang = 'zh-TW'): string {
  const messages = researchMessages(lang).failure;
  if (detail.checks?.some((check) => check.execution_result === 'budget_exceeded'))
    return messages.budget_exceeded;
  return messageFor(messages, detail.reason ?? '') ?? messages.unknown;
}

const timeOptions: Intl.DateTimeFormatOptions = {
  timeZone: 'Asia/Hong_Kong',
  year: 'numeric',
  month: 'short',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
};
const reportFormatters = {
  'zh-TW': new Intl.DateTimeFormat('zh-HK', timeOptions),
  en: new Intl.DateTimeFormat('en-HK', timeOptions),
};

export const TECHNICAL_ID_PATTERN =
  /\b(?:(?:snap|snapshot|snapshot_id|evidence|evidence_id|job|job_id|hash|content_hash)[:=]\s*)?(?:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|[0-9a-f]{64})\b/gi;

export function collectJobTechnicalIds(detail: ResearchJobDetail | null | undefined): Set<string> {
  const values = new Set<string>();
  if (!detail) return values;
  if (detail.job_id) values.add(detail.job_id);
  if (detail.instrument_id) values.add(detail.instrument_id);
  if (detail.snapshot_id) values.add(detail.snapshot_id);
  if (detail.snapshot?.snapshot_id) values.add(detail.snapshot.snapshot_id);
  for (const check of detail.checks ?? []) {
    if (check.snapshot_id) values.add(check.snapshot_id);
  }
  const result = detail.result;
  let reports: ResearchRoleResult[] = [];
  if (result) {
    if ('role' in result) {
      reports = [result];
    } else {
      const graph = result as ResearchGraphResult;
      if (graph.reports && typeof graph.reports === 'object') {
        reports = Object.values(graph.reports).filter(
          (item): item is ResearchRoleResult => Boolean(item && typeof item === 'object'),
        );
      }
    }
  }
  for (const report of reports) {
    if (report.snapshot_id) values.add(report.snapshot_id);
    for (const item of [...(report.findings ?? []), ...(report.counter_evidence ?? [])]) {
      if (item.evidence_id) values.add(item.evidence_id);
    }
    for (const ref of report.playbook_refs ?? []) {
      if (ref.evidence_id) values.add(ref.evidence_id);
      if (ref.content_hash) values.add(ref.content_hash);
    }
  }
  return values;
}

const BARE_TECHNICAL_ID_TOKEN = /^(?:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|[0-9a-f]{64})$/i;

export function redactTechnicalIds(
  value: string,
  lang: Lang = 'zh-TW',
  technicalValues?: Iterable<string | null | undefined>,
): string {
  const replacement = lang === 'en' ? '[see Evidence Drawer]' : '（詳見證據抽屜）';
  let cleaned = value;
  const exactTokens = technicalValues
    ? Array.from(
        new Set(
          Array.from(technicalValues).filter(
            (technical): technical is string => Boolean(technical && technical.length >= 8),
          ),
        ),
      ).sort((left, right) => right.length - left.length)
    : [];
  const compositeTokens: string[] = [];
  const bareTokens: string[] = [];
  for (const technical of exactTokens) {
    if (BARE_TECHNICAL_ID_TOKEN.test(technical)) {
      bareTokens.push(technical);
    } else {
      compositeTokens.push(technical);
    }
  }
  for (const technical of compositeTokens) {
    cleaned = cleaned.replaceAll(technical, replacement);
  }
  cleaned = cleaned.replace(TECHNICAL_ID_PATTERN, replacement);
  for (const technical of bareTokens) {
    cleaned = cleaned.replaceAll(technical, replacement);
  }
  return cleaned;
}

export function reportTime(stamp?: string, lang: Lang = 'zh-TW'): string {
  if (!stamp || !Number.isFinite(Date.parse(stamp))) return researchMessages(lang).invalidTime;
  return reportFormatters[lang].format(new Date(stamp));
}
