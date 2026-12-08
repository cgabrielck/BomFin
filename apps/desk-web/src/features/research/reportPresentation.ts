import type { ResearchJobDetail, ResearchRole } from '../../shared/transport/research';

const QUALITY: Record<string, string> = {
  quote_unavailable: '缺少報價：無法據此判斷目前成交價格',
  massive_snapshot_unavailable: '缺少市場報價快照',
  account_unavailable: '缺少可信帳戶資料，組合評估可能不完整',
  limits_unavailable: '缺少風控上限，無法評估可承受部位',
  account_after_cutoff: '帳戶更新晚於本次研究截止時間，未予採用',
  quote_after_cutoff: '報價更新晚於本次研究截止時間，未予採用',
  indicator_history_truncated: '技術指標僅展示近期歷史，最新數值維持完整',
  indicator_band_order_invalid: '這份舊快照的布林通道上下緣不一致，相關判讀不可採用；請重新發起研究取得修正結果',
  observations_unavailable: '缺少宏觀經濟數據',
  history_unavailable: '歷史價格暫時無法取得',
  indicators_unavailable: '技術指標歷史不足',
  source_coverage_unknown: '行情涵蓋口徑尚未核實',
  history_calendar_unavailable: '交易日曆暫時不可用，歷史新鮮度尚未核實',
  history_refresh_failed: '歷史價格更新失敗，可能仍參考較舊資料',
};

export function qualityText(code: string): string {
  return QUALITY[code] ?? code;
}

export function roleDescription(role: ResearchRole): string {
  switch (role) {
    case 'technical':
      return '檢視價格走勢、技術指標、觀察週期及判讀失效條件。';
    case 'portfolio':
      return '檢視帳戶集中度與風險限制；不代表此標的已獲准下單。';
    case 'discovery':
      return '檢視背景資訊與支持來源；資料不足時不強行形成觀點。';
  }
}

export function failureText(detail: ResearchJobDetail): string {
  if (detail.checks?.some((check) => check.execution_result === 'budget_exceeded'))
    return '研究資料超過本次模型讀取上限，這次結果未通過驗證。';
  switch (detail.reason) {
    case 'ValidationError':
      return '研究輸入資料格式未符合要求，未能產生報告。';
    case 'ResearchStoreError':
      return '研究資料快照未通過完整性檢查，未能產生報告。';
    case 'HarnessRejected':
      return '模型輸出未通過審查驗證，本次結果不予採用。';
    case 'DeadlineExceeded':
      return '研究超過處理時間上限，請稍後重試。';
    case 'Cancelled':
      return '研究已中止，未產出完整報告。';
    default:
      return '研究未能完成；可展開下方「工作編號與技術紀錄」查看詳細原因。';
  }
}

export function reportTime(stamp?: string): string {
  if (!stamp || !Number.isFinite(Date.parse(stamp))) return '時間未提供';
  return new Intl.DateTimeFormat('zh-HK', {
    timeZone: 'Asia/Hong_Kong',
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(new Date(stamp));
}
