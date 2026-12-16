import { getActiveLang, type Lang } from '../../shared/i18n/I18nContext';

/** UI examples only; not a security master, ranking or investment recommendation. */
export interface DemoCandidate {
  symbol: string;
  id: string;
  name: string;
  tag: string;
  why: string;
  horizon: string;
  missing: string;
}

interface DemoCandidateCopy {
  symbol: string;
  id: string;
  name: string;
  tag: readonly [string, string];
  why: readonly [string, string];
  horizon: readonly [string, string];
  missing: readonly [string, string];
}

const DEMO_CATALOG: readonly DemoCandidateCopy[] = [
  {
    symbol: 'AAPL',
    id: '11111111-1111-4111-8111-111111111111',
    name: 'Apple',
    tag: ['部分報告', 'Partial Report'],
    why: [
      '產品週期與需求變化值得追蹤；先比對公司披露，再核對市場預期。',
      'Product cycle and demand trends merit tracking; verify disclosures against consensus expectations.',
    ],
    horizon: ['波段觀察 · 數週（示例）', 'Swing Watch · Multi-Week (Sample)'],
    missing: ['缺即時行情與完整事件', 'Missing live feed & full events'],
  },
  {
    symbol: 'MSFT',
    id: '22222222-2222-4222-8222-222222222222',
    name: 'Microsoft',
    tag: ['初篩', 'Initial Screen'],
    why: [
      '雲端業務與資本支出的變化，可能影響未來獲利假設。',
      'Cloud growth and capex trends may shift forward earnings assumptions.',
    ],
    horizon: ['波段觀察 · 數週（示例）', 'Swing Watch · Multi-Week (Sample)'],
    missing: ['待驗證財務與研究來源', 'Financials & research sources unverified'],
  },
  {
    symbol: 'NVDA',
    id: '33333333-3333-4333-8333-333333333333',
    name: 'NVIDIA',
    tag: ['資料待補', 'Data Incomplete'],
    why: [
      '產業事件與需求訊號需要交叉核對；有持倉時優先評估變化。',
      'Industry catalysts and demand signals require cross-checking; prioritize if held.',
    ],
    horizon: ['事件觀察（示例）', 'Event Watch (Sample)'],
    missing: ['事件與價格資料不完整', 'Incomplete event & price data'],
  },
];

function materializeCandidate(entry: DemoCandidateCopy, lang: Lang): DemoCandidate {
  const idx = lang === 'en' ? 1 : 0;
  return {
    symbol: entry.symbol,
    id: entry.id,
    name: entry.name,
    tag: entry.tag[idx],
    why: entry.why[idx],
    horizon: entry.horizon[idx],
    missing: entry.missing[idx],
  };
}

export function getDemoCandidates(lang: Lang = getActiveLang()): DemoCandidate[] {
  return DEMO_CATALOG.map((entry) => materializeCandidate(entry, lang));
}

export const candidates: readonly DemoCandidate[] = DEMO_CATALOG.map((entry) =>
  materializeCandidate(entry, 'zh-TW'),
);

export type Candidate = DemoCandidate;
export type Scenario = 'sample' | 'offline' | 'missing' | 'empty';

export const findCandidate = (
  symbol: string,
  lang: Lang = getActiveLang(),
): DemoCandidate | undefined => {
  const entry = DEMO_CATALOG.find((item) => item.symbol === symbol);
  return entry ? materializeCandidate(entry, lang) : undefined;
};
